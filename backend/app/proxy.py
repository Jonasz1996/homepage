"""Het echte adres van de bezoeker achter een reverse proxy.

Gewoon: NPM → de nginx van de container → uvicorn met --proxy-headers. nginx zet X-Forwarded-For op het adres
waarvan NPM het verzoek kreeg (set_real_ip_from HOMEPAGE_NPM_IP) en uvicorn maakt daar request.client van. Dan doet
deze middleware niets.

Draait de API anders, zonder die nginx of zonder --proxy-headers (een eigen service-unit, NPM rechtstreeks naar de
API), dan is request.client de proxy zelf: elke sessie en elke regel in het auditlog krijgt het IP van NPM, en de
modus "van buitenaf" ziet iedereen als thuis. Voor een afzender die we vertrouwen (127.0.0.1, HOMEPAGE_NPM_IP en
HOMEPAGE_TRUSTED_PROXIES) neemt de middleware hier het adres over: het meest rechtse adres in X-Forwarded-For dat zelf
geen vertrouwde proxy is, anders X-Real-IP. Van een andere afzender gelooft ze niets: wie rechtstreeks verbindt, kan
anders elk adres voorwenden.

Komt een verzoek van een niet-vertrouwd privé-adres met een X-Forwarded-For of X-Real-IP voor iemand anders, dan
is dat bijna zeker een proxy die hier niet ingesteld is. Dat onthouden we (last_untrusted) en Aandacht toont het.
"""

import ipaddress
import time

from .config import get_settings

LOOPBACK = ("127.0.0.0/8", "::1/128")
# Hoe lang een gemelde, niet-vertrouwde proxy in Aandacht blijft na het laatste verzoek via die proxy.
HINT_TTL = 3600

_cache: tuple[str, list] | None = None
# {"proxy": ip, "client": ip, "at": epoch}: het laatste verzoek via een proxy die we niet vertrouwen.
last_untrusted: dict | None = None


def _ip(value: str | None):
    if not value:
        return None
    v = value.strip().strip('"')
    if v.startswith("[") and "]" in v:
        v = v[1:v.index("]")]
    elif v.count(":") == 1 and "." in v:
        v = v.split(":")[0]
    try:
        ip = ipaddress.ip_address(v)
    except ValueError:
        return None
    return ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped else ip


def trusted_networks() -> list:
    """127.0.0.1, HOMEPAGE_NPM_IP en HOMEPAGE_TRUSTED_PROXIES, als netwerken. Ongeldige waarden vallen weg."""
    global _cache
    s = get_settings()
    key = f"{s.npm_ip}|{s.trusted_proxies}"
    if _cache and _cache[0] == key:
        return _cache[1]
    nets = []
    # HOMEPAGE_NPM_IP mag ook een lijst zijn (een NPM-paar met failover: "192.168.1.5,192.168.1.6" of een netwerk).
    for raw in [*LOOPBACK, *s.npm_ip.split(","), *s.trusted_proxies.split(",")]:
        raw = raw.strip()
        if not raw:
            continue
        try:
            nets.append(ipaddress.ip_network(raw, strict=False))
        except ValueError:
            continue
    _cache = (key, nets)
    return nets


def is_trusted(ip) -> bool:
    return ip is not None and any(ip.version == n.version and ip in n for n in trusted_networks())


def real_client(peer: str | None, headers: dict) -> str | None:
    """Het adres van de bezoeker, of None als het het adres van de verbinding zelf blijft."""
    ip = _ip(peer)
    if not is_trusted(ip):
        return None
    chain = [_ip(x) for x in (headers.get("x-forwarded-for") or "").split(",")]
    for hop in reversed([c for c in chain if c is not None]):
        if not is_trusted(hop):
            return str(hop)
    real = _ip(headers.get("x-real-ip"))
    if real is not None and not is_trusted(real):
        return str(real)
    return None


def _note_untrusted(peer: str | None, headers: dict) -> None:
    global last_untrusted
    ip = _ip(peer)
    if ip is None or not ip.is_private or is_trusted(ip):
        return
    xff = [_ip(x) for x in (headers.get("x-forwarded-for") or "").split(",")]
    candidates = [next((c for c in reversed(xff) if c is not None), None), _ip(headers.get("x-real-ip"))]
    other = next((c for c in candidates if c is not None and c != ip), None)
    if other is not None:
        last_untrusted = {"proxy": str(ip), "client": str(other), "at": time.time()}


def untrusted_hint() -> dict | None:
    """De laatste niet-vertrouwde proxy van het afgelopen uur (voor Aandacht), of None."""
    h = last_untrusted
    return dict(h) if h and time.time() - h["at"] < HINT_TTL else None


# Altijd rechtstreeks, ook met HOMEPAGE_ALLEEN_VIA_PROXY: monitoring (Zabbix, ClusterForge), push-monitors, webhooks.
OPEN_PATHS = ("/api/healthz", "/api/ping")
OPEN_PREFIXES = ("/api/push/", "/api/hooks/")
DENIED = (b"Rechtstreeks op dit adres werkt het dashboard niet (geen TLS). Open het via je reverse proxy (https).\n"
          b"Direct access is disabled (no TLS). Open the dashboard through your reverse proxy (https).\n")
# {"proxy": ip, "at": epoch}: het laatste verzoek van een vertrouwde proxy die het adres van de bezoeker niet meegaf.
last_no_xff: dict | None = None
# {"peer": ip, "path": pad, "at": epoch}: het laatste verzoek dat rechtstreeks (zonder proxy) binnenkwam.
last_direct: dict | None = None


def _direct(scope) -> bool:
    """Kwam dit verzoek rechtstreeks, niet via loopback of een vertrouwde proxy, en niet van deze machine zelf?"""
    peer = scope["client"][0]
    ip = _ip(peer)
    if ip is None or is_trusted(ip):
        return False
    server = (scope.get("server") or (None,))[0]
    return not (server and _ip(server) == ip)


def _open_path(path: str) -> bool:
    return path in OPEN_PATHS or path.startswith(OPEN_PREFIXES)


def guard_on() -> bool:
    """Alleen aan met minstens één proxy naast loopback: anders zou niemand er nog bij kunnen."""
    s = get_settings()
    return bool(s.alleen_via_proxy) and len(trusted_networks()) > len(LOOPBACK)


def no_xff_hint() -> dict | None:
    h = last_no_xff
    return dict(h) if h and time.time() - h["at"] < HINT_TTL else None


def _note_no_xff(peer: str | None, real: str | None) -> None:
    """Uitrolbug 13/12: een NPM-host met een eigen `location /` onder Advanced zet geen X-Forwarded-For/X-Real-IP;
    dan blijft het adres van NPM zelf staan, ook al is NPM vertrouwd."""
    global last_no_xff
    ip = _ip(peer)
    if real is None and ip is not None and not ip.is_loopback and is_trusted(ip):
        last_no_xff = {"proxy": str(ip), "at": time.time()}


def direct_hint() -> dict | None:
    h = last_direct
    return dict(h) if h and time.time() - h["at"] < HINT_TTL else None


class ProxyMiddleware:
    """ASGI: zet scope["client"] op de bezoeker als het verzoek van een vertrouwde proxy kwam (zie boven)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        global last_direct
        if (scope["type"] in ("http", "websocket") and scope.get("client") and not _open_path(scope.get("path", ""))
                and _direct(scope)):
            if guard_on():
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": DENIED})
                return
            # Zonder X-Forwarded-For kwam het niet via een proxy: een toestel dat het dashboard over gewone http
            # opent. Met een proxy ingesteld is dat het lek uit de pentest (VIP zonder TLS): Aandacht meldt het.
            names = {k.lower() for k, _ in scope.get("headers") or []}
            if len(trusted_networks()) > len(LOOPBACK) and b"x-forwarded-for" not in names and b"x-real-ip" not in names:
                last_direct = {"peer": scope["client"][0], "path": scope.get("path", "")[:80], "at": time.time()}
        if scope["type"] in ("http", "websocket") and scope.get("client"):
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []
                       if k.lower() in (b"x-forwarded-for", b"x-real-ip")}
            if not _open_path(scope.get("path", "")):
                _note_no_xff(scope["client"][0], real_client(scope["client"][0], headers) if headers else None)
            if headers:
                peer, port = scope["client"][0], scope["client"][1]
                real = real_client(peer, headers)
                if real:
                    scope = dict(scope)
                    scope["client"] = (real, port)
                else:
                    _note_untrusted(peer, headers)
        await self.app(scope, receive, send)
