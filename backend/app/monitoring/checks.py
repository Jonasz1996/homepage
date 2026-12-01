"""De checks zelf: HTTP(S), ping, TCP en DNS (en de protocollen in protocols.py). Elke check geeft een Outcome terug en gooit nooit."""

import asyncio
import ipaddress
import json
import re
import secrets
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.parse import urlsplit

import dns.asyncresolver
import dns.exception
import dns.resolver
import dns.reversename
import httpx
from cryptography import x509

from ..schemas import BODY_METHODS, HTTP_METHODS, without_frontend_headers

TIMEOUT = 10.0
# Bovengrens voor één check in zijn geheel (DNS, verbinden, trage body): een hangende check blokkeert anders
# een plaats in de worker.
CHECK_TIMEOUT = 25.0
# Zoveel van de pagina lezen voor een woord- of JSON-controle.
MAX_BODY = 1_000_000
_PING_TIME = re.compile(r"time[=<]([\d.]+)\s*ms")
# Zelf doorverwijzingen volgen (rechtstreekse checks): hoogstens zoveel, zoals httpx.
MAX_REDIRECTS = 20
# Rechtstreeks naar een server op het LAN: lukt verbinden niet zo snel, dan via NPM (de route kan verouderd zijn).
DIRECT_CONNECT = 3.0


# Soorten die een protocol spreken (monitoring/protocols.py, ronde 17): Redis, PostgreSQL, MySQL, MQTT, Minecraft en
# een websocket.
PROTOCOL_KINDS = ("redis", "postgres", "mysql", "mqtt", "minecraft", "websocket", "mongodb",
                  "rabbitmq", "sqlserver", "kafka", "steam", "snmp")


def endpoint_of(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


@dataclass
class Outcome:
    ok: bool
    latency_ms: float | None = None
    status_code: int | None = None
    error: str | None = None
    cert_expires: datetime | None = None
    # http: de host waar de pagina na doorverwijzingen eindigde, als dat een andere is (bv. de loginpagina).
    redirected_to: str | None = None
    # Gezond, maar met een kanttekening op de tegel (bv. "zelfondertekend certificaat" op een privé-IP).
    note: str | None = None


def target_for(check: dict, url: str | None) -> str | None:
    """Het doel van de check; leeg = afgeleid van de URL van de service."""
    target = (check.get("target") or "").strip()
    if target:
        return target
    if not url:
        return None
    if check.get("type") == "http":
        return url
    if check.get("type") in PROTOCOL_KINDS:
        from .protocols import target_from_url
        return target_from_url(check["type"], url)
    parts = urlsplit(url)
    if check.get("type") == "dns":
        return parts.hostname
    if check.get("type") == "tcp":
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return f"{parts.hostname}:{port}"
    return parts.hostname


def _cert_expiry(response: httpx.Response) -> datetime | None:
    """Vervaldatum van het TLS-certificaat van de server die geantwoord heeft."""
    stream = response.extensions.get("network_stream")
    return _ssl_expiry(stream.get_extra_info("ssl_object") if stream else None)


def _ssl_expiry(ssl_object) -> datetime | None:
    if ssl_object is None:
        return None
    try:
        der = ssl_object.getpeercert(binary_form=True)
        return x509.load_der_x509_certificate(der).not_valid_after_utc if der else None
    except (ValueError, AttributeError):
        return None


_BRACKET = re.compile(r"""\[\s*(?:(\d+)|'([^']*)'|"([^"]*)")\s*\]""")


def path_parts(path: str) -> list[str]:
    """Ronde 20 nr. 1: een JSON-pad zoals Kuma en Gatus het schrijven ($.data.items[0].naam, $["a b"]) of zoals hier
    (data.items.0.naam), als lijst van stukken."""
    p = str(path).strip()
    if p.startswith("$"):
        p = p[1:]
    p = _BRACKET.sub(lambda m: "." + next(g for g in m.groups() if g is not None), p)
    return [part for part in p.split(".") if part != ""]


def _lookup(data, path: str):
    for part in path_parts(path):
        if isinstance(data, list):
            try:
                data = data[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


def _content_error(check: dict, body: bytes) -> str | None:
    """Woord- en JSON-controle op de inhoud. None = in orde."""
    keyword = (check.get("keyword") or "").strip()
    if keyword:
        text = body.decode("utf-8", errors="replace")
        found = keyword in text if check.get("keyword_case") else keyword.lower() in text.lower()
        if check.get("keyword_absent") and found:
            return f"'{keyword}' staat op de pagina"[:300]
        if not check.get("keyword_absent") and not found:
            return f"'{keyword}' niet gevonden"[:300]
    path = (check.get("json_path") or "").strip()
    if path:
        try:
            value = _lookup(json.loads(body), path)
        except ValueError:
            return "Antwoord is geen JSON"
        expected = check.get("json_value")
        if value is None:
            return f"{path} ontbreekt"[:300]
        if expected not in (None, "") and str(value).lower() != str(expected).lower():
            return f"{path} = {value} (verwacht {expected})"[:300]
    return None


def _accept_rule(check: dict) -> str | None:
    """Geldige statuscodes als tekst (200-299,401); oude checks hadden één code in expect_status."""
    rule = str(check.get("accept") or check.get("expect_status") or "").replace(" ", "")
    return rule or None


def accepted(code: int, check: dict) -> bool:
    rule = _accept_rule(check)
    if not rule:
        return code < 400
    for part in rule.split(","):
        lo, _, hi = part.partition("-")
        try:
            if int(lo) <= code <= int(hi or lo):
                return True
        except ValueError:
            continue
    return False


BODY_TYPES = {"json": "application/json", "form": "application/x-www-form-urlencoded", "text": "text/plain"}


async def check_http(target: str, check: dict, client: httpx.AsyncClient | None = None) -> Outcome:
    need_body, method, follow, timeout, headers, body = _request_parts(check)
    own = client is None
    client = client or httpx.AsyncClient(verify=not check.get("insecure"), timeout=TIMEOUT, follow_redirects=True)
    start = time.perf_counter()
    try:
        async with client.stream(method, target, headers=headers, content=body, timeout=timeout,
                                 follow_redirects=follow) as r:
            ms = (time.perf_counter() - start) * 1000
            cert = _cert_expiry(r) if r.url.scheme == "https" else None
            data = await _read(r, need_body and method != "HEAD")
        start_host = (urlsplit(target).hostname or "").lower()
        end_host = (r.url.host or "").lower()
        if not follow and r.is_redirect:
            end_host = (urlsplit(str(r.url.join(r.headers.get("location", "")))).hostname or "").lower()
        ok, error, moved = _verdict(check, r.status_code, start_host, end_host, data, need_body and method != "HEAD",
                                    r.headers)
        return Outcome(ok, round(ms, 1), r.status_code, error, cert, moved)
    except httpx.TimeoutException:
        return Outcome(False, error="Time-out")
    except httpx.HTTPError as e:
        return Outcome(False, error=_short(e))
    finally:
        if own:
            await client.aclose()


def _bare(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def header_error(check: dict, headers) -> str | None:
    """Ronde 11 nr. 3: een header die een waarde moet bevatten (hoofdletters tellen niet), zoals de header-conditie
    van Gatus. Zonder waarde: de header moet er gewoon zijn."""
    name = str(check.get("header_name") or "").strip()
    if not name or headers is None:
        return None
    got = headers.get(name)
    if got is None:
        return f"Header {name} ontbreekt"
    want = str(check.get("header_value") or "").strip()
    if want and want.lower() not in str(got).lower():
        return f"Header {name} is '{str(got)[:80]}', verwacht '{want}'"[:300]
    return None


def _verdict(check: dict, code: int, start_host: str, end_host: str, data: bytes, content: bool,
             headers=None) -> tuple[bool, str | None, str | None]:
    """(ok, fout, doorverwezen naar) voor een antwoord."""
    # Doorverwezen naar een andere host: meestal de loginpagina van Authentik of Cloudflare Access. Die antwoordt
    # 200, ook als de app erachter dood is, dus dat is niet gezond. www.x en x tellen als dezelfde host.
    moved = end_host if end_host and _bare(end_host) != _bare(start_host) else None
    ok = accepted(code, check)
    rule = _accept_rule(check)
    error = None if ok else f"HTTP {code}" + (f" (verwacht {rule})" if rule else "")
    if not ok and not rule and code in (502, 504):
        error += ": doel antwoordt niet"  # NPM (of een andere proxy) leeft, de app erachter niet
    # Mag wel: als je het zelf zo instelt, of als je bewust de doorverwijzing zelf test (niet volgen, met een eigen
    # regel voor de statuscode, bv. 302).
    allowed = check.get("redirect_ok") or (rule and check.get("follow_redirects") is False and 300 <= code < 400)
    if ok and moved and not allowed:
        ok, error = False, f"Doorverwezen naar {moved} (loginpagina?)"
    if ok and content:
        error = _content_error(check, data)
        ok = error is None
    if ok:
        error = header_error(check, headers)
        ok = error is None
    return ok, error, moved


def _request_parts(check: dict) -> tuple[bool, str, bool, float, dict, str | None]:
    need_body = bool((check.get("keyword") or "").strip() or (check.get("json_path") or "").strip())
    method = check.get("method") if check.get("method") in HTTP_METHODS else "GET"
    follow = check.get("follow_redirects") is not False
    timeout = _seconds(check.get("timeout"), TIMEOUT)
    own = without_frontend_headers({str(k): str(v) for k, v in (check.get("headers") or {}).items()})
    headers = {"User-Agent": "homepage-monitor/1.0", **own}
    body = check.get("body") if method in BODY_METHODS else None
    if body is not None:
        headers.setdefault("Content-Type", BODY_TYPES.get(check.get("body_type") or "", "application/json"))
    return need_body, method, follow, timeout, headers, body


async def _read(r: httpx.Response, need: bool) -> bytes:
    data = b""
    if need:
        async for chunk in r.aiter_bytes():
            data += chunk
            if len(data) >= MAX_BODY:
                break
    return data


def _ascii_host(u: httpx.URL) -> str:
    """De naam zoals nginx hem doorgeeft: IDN als punycode, zonder punt op het einde."""
    return u.raw_host.decode("ascii").rstrip(".").lower()


def _host_header(u: httpx.URL) -> str:
    host = _ascii_host(u)
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{u.port}" if u.port else host


def _origin(u: httpx.URL) -> tuple[str, str, int]:
    return u.scheme, _ascii_host(u), u.port or (443 if u.scheme == "https" else 80)


def _next_headers(headers: dict, here: httpx.URL, nxt: httpx.URL) -> dict:
    """Zoals httpx bij een doorverwijzing: Authorization alleen naar dezelfde plek (of van http naar https op dezelfde
    host), en een eigen Cookie-header alleen bij de eerste vraag."""
    a, b = _origin(here), _origin(nxt)
    keep_auth = a == b or (a[1] == b[1] and a[0] == "http" and a[2] == 80 and b[0] == "https" and b[2] == 443)
    return {k: v for k, v in headers.items()
            if k.lower() != "cookie" and (keep_auth or k.lower() != "authorization")}


def _redirected(method: str, body: str | None, code: int) -> tuple[str, str | None]:
    """Zoals een browser (en httpx): na 303, en na 301/302 op een POST, wordt het een GET zonder body."""
    if (code == 303 and method != "HEAD") or (code in (301, 302) and method == "POST"):
        return "GET", None
    return method, body


class _ChainCookies:
    """Cookies binnen één check (een app die een cookie zet en dan doorverwijst), met de regels van een gewone
    cookiejar maar op het adres met de naam. De clients voor checks zonder DNS bewaren er geen: daar is het IP de
    sleutel, en dan kregen alle apps achter NPM (of op dezelfde server) elkaars cookies."""

    def __init__(self) -> None:
        self.jar = httpx.Cookies()

    def take(self, logical: httpx.URL, r: httpx.Response) -> None:
        self.jar.extract_cookies(httpx.Response(r.status_code, headers=r.headers,
                                                request=httpx.Request(r.request.method, logical)))

    def header(self, logical: httpx.URL) -> str | None:
        req = httpx.Request("GET", logical)
        self.jar.set_cookie_header(req)
        return req.headers.get("cookie")


async def check_http_direct(logical: httpx.URL, check: dict, clients: "HttpClients | None", table, route) -> Outcome:
    """Zoals check_http, maar zonder DNS (monitoring/routes.py): rechtstreeks naar de server achter NPM, met de headers
    die NPM meestuurt, of (route.npm) naar het IP van NPM zelf, met de naam in Host en SNI. Doorverwijzingen volgen we
    zelf, in namen: zo blijft "doorverwezen naar een andere host" kloppen, en gaat een doorverwijzing naar een andere
    naam achter NPM ook zonder DNS. Een naam die NPM niet kent (een externe login): vanaf daar zoals vroeger."""
    need_body, method, follow, timeout, headers, body = _request_parts(check)
    start_host = (logical.host or "").lower()
    own: list[httpx.AsyncClient] = []

    def client_for(insecure: bool) -> httpx.AsyncClient:
        if clients is not None:
            return clients.get(insecure)
        c = httpx.AsyncClient(verify=not insecure, timeout=TIMEOUT)
        own.append(c)
        return c

    def bare_for(insecure: bool) -> httpx.AsyncClient:
        if clients is not None:
            return clients.bare(insecure)
        c = httpx.AsyncClient(verify=not insecure, timeout=TIMEOUT, cookies=_no_cookies())
        own.append(c)
        return c

    cookies = _ChainCookies()
    start = time.perf_counter()
    hops = 0
    try:
        while True:
            if (not route.npm and logical.scheme == "https" and route.cert and not check.get("insecure")
                    and route.cert <= datetime.now(timezone.utc)):
                # Via de naam faalt de TLS-handshake met NPM (ook op een tussenstap), net als in de browser;
                # rechtstreeks zien we het alleen in NPM.
                return Outcome(False, error=f"Certificaat verlopen op {route.cert:%d/%m/%Y} (volgens NPM)",
                               cert_expires=route.cert)
            host = _host_header(logical)
            ext = {}
            if route.npm:
                # NPM kiest de proxy host op de naam: in SNI (het certificaat wordt gecontroleerd zoals vroeger) en
                # in Host. Geen verbinding hergebruiken: die hoort bij de naam van de vorige check.
                hdrs = {**headers, "Host": host, "Connection": "close"}
                if logical.scheme == "https":
                    ext["sni_hostname"] = _ascii_host(logical)
                client = bare_for(bool(check.get("insecure")))
            else:
                hdrs = {**headers, "Host": host, "X-Forwarded-Proto": logical.scheme,
                        "X-Forwarded-Scheme": logical.scheme, "X-Forwarded-Host": host}
                # Net als NPM: een https-server erachter heeft meestal een eigen certificaat, dat niemand controleert.
                client = bare_for(route.scheme == "https" or bool(check.get("insecure")))
            jar = cookies.header(logical)
            if jar:
                hdrs["Cookie"] = jar
            hop_timeout = timeout if route.npm else httpx.Timeout(timeout, connect=min(timeout, DIRECT_CONNECT))
            try:
                async with client.stream(method, route.url(logical), headers=hdrs, content=body, timeout=hop_timeout,
                                         follow_redirects=False, extensions=ext) as r:
                    cookies.take(logical, r)
                    if follow and r.is_redirect:
                        if hops >= MAX_REDIRECTS:
                            # Zoals httpx: een kringetje van doorverwijzingen is een fout, geen 302.
                            return Outcome(False, error="Exceeded maximum allowed redirects.")
                        nxt = logical.join(r.headers.get("location", ""))
                        code = r.status_code
                    else:
                        ms = (time.perf_counter() - start) * 1000
                        # Via NPM: het certificaat dat NPM voor de naam toont (zoals vroeger); rechtstreeks: dat uit NPM.
                        cert = None if logical.scheme != "https" else (route.npm and _cert_expiry(r)) or route.cert
                        data = await _read(r, need_body and method != "HEAD")
                        end_host = (logical.host or "").lower()
                        if r.is_redirect:
                            end_host = (logical.join(r.headers.get("location", "")).host or "").lower()
                        ok, error, moved = _verdict(check, r.status_code, start_host, end_host, data,
                                                    need_body and method != "HEAD", r.headers)
                        return Outcome(ok, round(ms, 1), r.status_code, error, cert, moved)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                # De server niet te bereiken: misschien is hij verhuisd en is de route nog van voor de wijziging in
                # NPM. De volgende ronde probeert hem opnieuw; nu via NPM, zoals de link: is de server echt weg, dan
                # geeft NPM een 502.
                alt = None
                if not route.npm:
                    from .routes import suspect
                    suspect(route.where)
                    alt = table.npm_for(logical.host, logical.scheme)
                if alt is None:
                    return Outcome(False, error=f"{'Time-out' if isinstance(e, httpx.TimeoutException) else _short(e)}"
                                                f" ({route.label})"[:300])
                route = alt
                continue
            except httpx.TimeoutException:
                return Outcome(False, error=f"Time-out ({route.label})")
            except httpx.HTTPError as e:
                return Outcome(False, error=f"{_short(e)} ({route.label})"[:300])
            hops += 1
            method, body = _redirected(method, body, code)
            headers = _next_headers(headers, logical, nxt)
            nxt_route = (table.find(nxt.host, nxt.path or "/", nxt.scheme, nxt.port)
                         if nxt.scheme in ("http", "https") else None)
            if nxt_route is None:
                return await _rest_by_name(nxt, check, clients, client_for, method, body, headers, need_body, timeout,
                                           start, start_host)
            logical, route = nxt, nxt_route
    finally:
        for c in own:
            await c.aclose()


async def _rest_by_name(url: httpx.URL, check: dict, clients, client_for, method: str, body: str | None, headers: dict,
                        need_body: bool, timeout: float, start: float, start_host: str) -> Outcome:
    """Een doorverwijzing naar een naam die NPM niet kent: verder zoals een gewone check."""
    client = client_for(bool(check.get("insecure")))
    try:
        async with client.stream(method, url, headers=headers, content=body, timeout=timeout,
                                 follow_redirects=True) as r:
            ms = (time.perf_counter() - start) * 1000
            cert = _cert_expiry(r) if r.url.scheme == "https" else None
            data = await _read(r, need_body and method != "HEAD")
    except httpx.TimeoutException:
        return Outcome(False, error="Time-out")
    except httpx.HTTPError as e:
        return Outcome(False, error=_short(e))
    ok, error, moved = _verdict(check, r.status_code, start_host, (r.url.host or "").lower(), data,
                                need_body and method != "HEAD", r.headers)
    return Outcome(ok, round(ms, 1), r.status_code, error, cert, moved)


def _seconds(value, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(v, 1.0), 60.0)


DNS_RECORDS = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA", "PTR", "SOA")


def dns_values(record: str, answer) -> list[str]:
    """De antwoorden als tekst: een IP, een naam zonder punt achteraan (CNAME, NS), "10 mail.x" (MX) of de tekst (TXT)."""
    out = []
    for r in answer:
        if record == "TXT":
            out.append(b"".join(getattr(r, "strings", ()) or ()).decode("utf-8", "replace"))
        elif record == "MX":
            out.append(f"{r.preference} {r.exchange.to_text().rstrip('.').lower()}")
        elif record in ("CNAME", "NS", "PTR"):
            out.append(r.target.to_text().rstrip(".").lower())
        elif record == "SRV":
            out.append(f"{r.priority} {r.weight} {r.port} {r.target.to_text().rstrip('.').lower()}")
        elif record == "SOA":
            out.append(f"{r.mname.to_text().rstrip('.').lower()} {r.rname.to_text().rstrip('.').lower()} {r.serial}")
        else:
            out.append(r.to_text())
    return sorted(out)


def dns_match(record: str, expect: str, values: list[str]) -> bool:
    """Klopt het verwachte antwoord? TXT: komt erin voor (bv. v=spf1); MX: de naam, met of zonder voorrang; anders gelijk."""
    if record == "TXT":
        return any(expect in v for v in values)
    want = expect.strip().rstrip(".").lower() if record != "A" and record != "AAAA" else expect.strip()
    if record in ("CAA", "SOA"):
        # Ronde 18 nr. 1: CAA '0 issue "letsencrypt.org"' bevat letsencrypt.org; SOA bevat de naamserver of het serienummer.
        return any(want in v.lower() for v in values)
    if record == "MX":
        return any(want == v or want == v.partition(" ")[2] for v in values)
    if record == "SRV":
        # De volledige regel, de naam, of "poort naam".
        return any(want in (v, v.split(" ", 3)[3], " ".join(v.split(" ")[2:])) for v in values)
    return want in values


async def check_dns(target: str, check: dict) -> Outcome:
    """Lost de naam op (via een gekozen DNS-server, bv. AdGuard) en vergelijkt eventueel met het verwachte antwoord.
    Records: A, AAAA, CNAME, MX, TXT en NS (ronde 9 nr. 3); SRV, CAA, PTR en SOA (ronde 18 nr. 1). PTR mag een IP als doel."""
    name = target.strip().rstrip(".")
    if check.get("record") == "PTR":
        try:
            name = dns.reversename.from_address(name).to_text().rstrip(".")
        except (ValueError, dns.exception.SyntaxError):
            pass  # al een naam, bv. 245.0.168.192.in-addr.arpa
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
        return Outcome(False, error="Ongeldige naam")
    resolver = dns.asyncresolver.Resolver(configure=not check.get("dns_server"))
    if check.get("dns_server"):
        try:
            resolver.nameservers = [str(ipaddress.ip_address(str(check["dns_server"]).strip()))]
        except ValueError:
            return Outcome(False, error="DNS-server moet een IP-adres zijn")
    resolver.lifetime = _seconds(check.get("timeout"), 5)
    try:
        resolver.port = int(check.get("dns_port") or 53)
    except (TypeError, ValueError):
        return Outcome(False, error="DNS-poort klopt niet")
    start = time.perf_counter()
    try:
        record = check.get("record") if check.get("record") in DNS_RECORDS else "A"
        answer = await resolver.resolve(name, record)
    except dns.resolver.NXDOMAIN:
        return Outcome(False, error="Naam bestaat niet (NXDOMAIN)")
    except dns.resolver.NoAnswer:
        return Outcome(False, error=f"Geen {record}-record voor {name}")
    except dns.exception.Timeout:
        return Outcome(False, error="Time-out")
    except dns.exception.DNSException as e:
        return Outcome(False, error=_short(e))
    ms = round((time.perf_counter() - start) * 1000, 1)
    values = dns_values(record, answer)
    expect = (check.get("expect") or "").strip()
    if expect and not dns_match(record, expect, values):
        return Outcome(False, ms, error=f"{name} {record} → {', '.join(values) or 'niets'} (verwacht {expect})"[:300])
    return Outcome(True, ms)


def tls_context(insecure: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


async def check_tcp(target: str, timeout: float = 5, check: dict | None = None) -> Outcome:
    """Verbinden op host:poort. Met tls (ronde 7 nr. 6, zoals LDAPS, SMTPS, IMAPS): ook de TLS-handshake, het
    certificaat (tenzij insecure) en hoe lang het nog geldt. tls_name: de naam op het certificaat als je op IP
    checkt (SNI en controle)."""
    check = check or {}
    host, _, port = target.rpartition(":")
    if not host or not port.isdigit():
        return Outcome(False, error="Doel moet host:poort zijn")
    host = host.strip("[]")
    tls = bool(check.get("tls"))
    starttls = check.get("starttls") if tls else None
    kwargs = {}
    if tls:
        kwargs = {"ssl": tls_context(bool(check.get("insecure"))),
                  "server_hostname": (check.get("tls_name") or "").strip() or host}
    start = time.perf_counter()
    try:
        async with asyncio.timeout(timeout):
            if starttls:
                reader, writer = await asyncio.open_connection(host, int(port))
                try:
                    await _starttls(reader, writer, starttls)
                    await writer.start_tls(kwargs["ssl"], server_hostname=kwargs["server_hostname"])
                except BaseException:
                    writer.close()
                    raise
            else:
                _, writer = await asyncio.open_connection(host, int(port), **kwargs)
        ms = (time.perf_counter() - start) * 1000
        expires = _ssl_expiry(writer.get_extra_info("ssl_object")) if tls else None
        writer.close()
        return Outcome(True, round(ms, 1), cert_expires=expires)
    except StartTlsError as e:
        return Outcome(False, error=str(e)[:300])
    except (asyncio.TimeoutError, TimeoutError):
        return Outcome(False, error="Time-out")
    except ssl.SSLCertVerificationError as e:
        hint = "" if check.get("tls_name") or not _is_ip(host) else ": vul de naam op het certificaat in, of kies insecure"
        return Outcome(False, error=f"Certificaat niet vertrouwd ({e.verify_message}){hint}"[:300])
    except ssl.SSLError as e:
        return Outcome(False, error=f"TLS mislukt ({e.reason or e}): spreekt deze poort wel TLS?"[:300])
    except OSError as e:
        return Outcome(False, error=_short(e))


class StartTlsError(Exception):
    pass


# STARTTLS (ronde 8 nr. 2): wat de server eerst zegt, en dan (commando, wat hij moet antwoorden) na elkaar. SMTP: eerst
# EHLO, dan STARTTLS (niet samen versturen: zonder PIPELINING mag dat niet).
STARTTLS = {
    "smtp": ("220", [(b"EHLO homepage\r\n", "250"), (b"STARTTLS\r\n", "220")]),
    "imap": ("* OK", [(b"a1 STARTTLS\r\n", "a1 OK")]),
    "pop3": ("+OK", [(b"STLS\r\n", "+OK")]),
}


async def _reply(reader) -> str:
    """Eén antwoord; bij SMTP over meerdere regels (250-...) tot de laatste (250 ...)."""
    while True:
        line = (await reader.readline()).decode("utf-8", errors="replace").rstrip("\r\n")
        if not line:
            raise StartTlsError("De server sloot de verbinding voor STARTTLS")
        if not (len(line) > 3 and line[:3].isdigit() and line[3] == "-"):
            return line


async def _starttls(reader, writer, kind: str) -> None:
    hello, steps = STARTTLS[kind]
    greeting = await _reply(reader)
    if not greeting.startswith(hello):
        raise StartTlsError(f"Geen {kind.upper()}-server: {greeting[:80]}")
    for command, ok in steps:
        writer.write(command)
        await writer.drain()
        answer = await _reply(reader)
        if not answer.startswith(ok):
            word = command.split()[-1 if kind != "smtp" else 0].decode()
            raise StartTlsError(f"{word} geweigerd: {answer[:80]}")


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def kill(proc: asyncio.subprocess.Process) -> None:
    """Kindproces stoppen en opruimen, zodat er na een time-out geen ping (of pg_restore) blijft hangen."""
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), 2)
    except asyncio.TimeoutError:
        pass


PING_COUNT = 3
PING_SIZE = 56
LOSS = "verlies"
_PING_SENT = re.compile(r"(\d+) packets transmitted, (\d+) (?:packets )?received")
_PING_AVG = re.compile(r"= [\d.]+/([\d.]+)/")


def ping_count(check: dict | None) -> int:
    try:
        n = int((check or {}).get("ping_count") or PING_COUNT)
    except (TypeError, ValueError):
        n = PING_COUNT
    return min(max(n, 1), 10)


def ping_result(text: str, returncode: int, check: dict | None = None) -> Outcome | None:
    """Ronde 10 nr. 1: de uitvoer van ping met meer pakketten. Gezond zolang er één antwoord terugkomt; het
    gemiddelde is de responstijd, en boven de drempel (loss_pct, standaard 50 %) de kanttekening "verlies: 67 %"."""
    sent = _PING_SENT.search(text)
    if not sent:
        m = _PING_TIME.search(text)
        return Outcome(True, float(m.group(1))) if returncode == 0 and m else None
    total, got = int(sent.group(1)), int(sent.group(2))
    if not total or not got:
        return None
    avg = _PING_AVG.search(text)
    first = _PING_TIME.search(text)
    latency = float(avg.group(1)) if avg else float(first.group(1)) if first else None
    loss = round(100 * (total - got) / total)
    out = Outcome(True, latency)
    try:
        limit = int((check or {}).get("loss_pct") or 50)
    except (TypeError, ValueError):
        limit = 50
    if loss and loss >= limit:
        out.note = f"{LOSS}: {loss} %"
    return out


def ping_size(check: dict | None) -> int | None:
    """Ronde 21 nr. 5: -s voor ping, alleen als het niet de standaard (56 bytes) is."""
    try:
        n = int((check or {}).get("ping_size") or 0)
    except (TypeError, ValueError):
        return None
    return min(n, 65500) if n > 0 and n != PING_SIZE else None


def ping_args(target: str, check: dict | None) -> list[str]:
    size = ping_size(check)
    return ["ping", "-c", str(ping_count(check)), "-i", "0.2", "-W", "2", "-n",
            *(["-s", str(size)] if size else []), target]


async def check_ping(target: str, check: dict | None = None) -> Outcome:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:_-]*", target):
        return Outcome(False, error="Ongeldig doel")
    count = ping_count(check)
    try:
        proc = await asyncio.create_subprocess_exec(
            *ping_args(target, check),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return Outcome(False, error="ping niet geïnstalleerd")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=5 + count * 0.2)
    except (asyncio.TimeoutError, asyncio.CancelledError) as e:
        await kill(proc)
        if isinstance(e, asyncio.CancelledError):
            raise
        return Outcome(False, error="Time-out")
    res = ping_result(out.decode(errors="replace"), proc.returncode, check)
    if res is not None:
        return res
    return Outcome(False, error=(err.decode(errors="replace").strip() or "Geen antwoord")[:300])


def _no_cookies() -> CookieJar:
    """Een cookiejar die niets bewaart."""
    return CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))


class HttpClients:
    """Twee gedeelde clients (met en zonder certificaatcontrole), zodat verbindingen hergebruikt worden. Voor checks
    zonder DNS (op een IP) twee aparte, zonder cookies: één jar per IP zou cookies tussen apps delen."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._clients: dict[bool, httpx.AsyncClient] = {}
        self._bare: dict[bool, httpx.AsyncClient] = {}
        self.transport = transport  # alleen voor tests

    def _new(self, insecure: bool, **kw) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            verify=not insecure, timeout=TIMEOUT, follow_redirects=True,
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
            transport=self.transport, **kw,
        )

    def get(self, insecure: bool) -> httpx.AsyncClient:
        if insecure not in self._clients:
            self._clients[insecure] = self._new(insecure)
        return self._clients[insecure]

    def bare(self, insecure: bool) -> httpx.AsyncClient:
        if insecure not in self._bare:
            self._bare[insecure] = self._new(insecure, cookies=_no_cookies())
        return self._bare[insecure]

    async def aclose(self) -> None:
        for c in [*self._clients.values(), *self._bare.values()]:
            await c.aclose()
        self._clients.clear()
        self._bare.clear()


# Deze soorten draaien niet hier: push wacht op een signaal (monitoring/push.py), container en api hebben de
# database nodig voor de Portainer-tegel of de sleutels (monitoring/integrationchecks.py, via de worker).
NOT_HERE = ("push", "container", "api")


SLOW = "traag"


def slow_note(check: dict, out: Outcome) -> Outcome:
    """Ronde 9 nr. 4: gezond maar trager dan de drempel (slow_ms) = de kanttekening "traag: 812 ms", niet down."""
    try:
        limit = int(check.get("slow_ms") or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit and out.ok and out.latency_ms is not None and out.latency_ms > limit:
        text = f"{SLOW}: {round(out.latency_ms)} ms"
        out.note = f"{out.note}, {text}" if out.note else text
    return out


async def run_check(check: dict, url: str | None, clients: HttpClients | None = None, routes=None) -> Outcome:
    """routes: de tabel uit monitoring/routes.py; dan gaat een check op een naam achter NPM rechtstreeks."""
    try:
        async with asyncio.timeout(max(CHECK_TIMEOUT, _seconds(check.get("timeout"), 0) + 5)):
            out = slow_note(check, await _run_check(check, url, clients, routes))
    except TimeoutError:
        out = Outcome(False, error="Time-out")
    except Exception as e:  # noqa: BLE001 - een fout in een check is een mislukte check, geen bevroren tegel
        return Outcome(False, error=f"Interne fout in de check: {type(e).__name__}")
    if check.get("invert"):
        from .protocols import inverted
        return inverted(out)
    return out


async def check_service(maker, sid: int, check: dict, url: str | None, clients: HttpClients) -> Outcome:
    """Eender welke check van tegel sid, ook de containercheck en de API van de tegel (die hebben de database nodig
    voor de sleutels). Een push-check heeft niets om na te kijken: die wacht op signalen."""
    if check.get("type") not in NOT_HERE:
        from . import routes
        return await run_check(check, url, clients, await routes.table(maker))
    if check.get("type") == "push":
        return Outcome(False, error="Een push-check wacht op signalen")
    from ..models import Service
    from . import integrationchecks
    try:
        async with asyncio.timeout(CHECK_TIMEOUT + 35), maker() as db:
            if check.get("type") == "container":
                return await integrationchecks.check_container(db, check, clients)
            service = await db.get(Service, sid)
            if service is None:
                return Outcome(False, error="Tegel bestaat niet meer")
            return await integrationchecks.check_api(db, service, check, clients)
    except TimeoutError:
        return Outcome(False, error="Time-out")


CACHE_BUST = "_cb"


def cache_busted(target: str) -> str:
    """Ronde 20 nr. 5 (Kuma 2.0: cache buster): een willekeurige parameter achter het adres, zodat Cloudflare of een
    proxy geen bewaarde pagina geeft terwijl de app zelf plat ligt."""
    return str(httpx.URL(target).copy_set_param(CACHE_BUST, secrets.token_hex(6)))


async def _run_check(check: dict, url: str | None, clients: HttpClients | None = None, routes=None) -> Outcome:
    kind = check.get("type")
    if kind in NOT_HERE:
        return Outcome(False, error=f"Check {kind} loopt via de worker")
    target = target_for(check, url)
    if not target:
        return Outcome(False, error="Geen doel ingesteld")
    # Zonder DNS (monitoring/routes.py): rechtstreeks naar de server achter NPM, of naar NPM op zijn IP.
    plan = routes.plan(check, url) if routes is not None else None
    if kind == "http":
        if check.get("cache_bust"):
            target = cache_busted(target)
        if plan is not None and plan.route is not None:
            return await check_http_direct(httpx.URL(target), check, clients, routes, plan.route)
        client = clients.get(bool(check.get("insecure"))) if clients else None
        out = await check_http(target, check, client)
        if not out.ok and not check.get("insecure") and self_signed_ok(target, out.error):
            # Een privé-IP met een eigen certificaat (Proxmox op :8006, PBS op :8007, een NAS): het certificaat kan
            # niet kloppen voor een IP, dus niet down daarvoor. Wel gezond met een label, zodat je het ziet.
            again = await check_http(target, {**check, "insecure": True}, clients.get(True) if clients else None)
            if again.ok:
                again.note = SELF_SIGNED
            return again if again.ok else out
        return out
    if kind == "tcp":
        if plan is not None and plan.target:
            target = plan.target
        return await check_tcp(target, _seconds(check.get("timeout"), 5), check)
    if kind == "ping":
        if plan is not None and plan.target:
            target = plan.target
        return await check_ping(target, check)
    if kind == "dns":
        return await check_dns(target, check)
    if kind in PROTOCOL_KINDS:
        from .protocols import check_protocol
        return await check_protocol(kind, target, check)
    return Outcome(False, error=f"Onbekend check-type {kind!r}")


SELF_SIGNED = "zelfondertekend certificaat"
_UNTRUSTED = "Certificaat niet vertrouwd"


def private_ip(host: str | None) -> bool:
    """Een IP-adres op het eigen netwerk (geen naam: een naam hoort een echt certificaat te hebben)."""
    try:
        ip = ipaddress.ip_address((host or "").strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def self_signed_ok(target: str, error: str | None) -> bool:
    """Mag deze certificaatfout door met een label? Alleen op een privé-IP, en niet als het certificaat verlopen is
    (dat blijft down: dan weigert ook de browser, en dat wil je weten)."""
    if not error or not error.startswith(_UNTRUSTED) or "expired" in error.lower():
        return False
    try:
        return private_ip(urlsplit(target).hostname) and urlsplit(target).scheme == "https"
    except ValueError:
        return False


# Veelvoorkomende netwerkfouten in gewone taal (de originele tekst staat erachter).
_FRIENDLY = (
    ("Name or service not known", "DNS: naam onbekend"),
    ("Temporary failure in name resolution", "DNS: geen antwoord"),
    ("nodename nor servname", "DNS: naam onbekend"),
    ("Connection refused", "Verbinding geweigerd"),
    ("No route to host", "Geen route naar host"),
    ("Network is unreachable", "Netwerk onbereikbaar"),
    ("CERTIFICATE_VERIFY_FAILED", _UNTRUSTED),
)


def _short(e: Exception) -> str:
    text = str(e) or type(e).__name__
    if isinstance(e, ConnectionRefusedError) and "refused" not in text:
        return f"Verbinding geweigerd ({text})"[:300]  # asyncio zegt alleen "Connect call failed"
    for needle, label in _FRIENDLY:
        if needle in text:
            return f"{label} ({text})"[:300]
    return text[:300]
