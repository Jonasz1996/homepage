"""Import van homepage.dev services.yaml en import/export in ons eigen YAML-formaat."""

import json
import re
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outside
from ..db import get_db
from ..deps import audit, current_session, current_user
from ..integrations import REGISTRY
from ..layout import load_pages, record_revision
from ..models import Group, Page, Service, Session, User
from ..monitoring.checks import PING_COUNT, PING_SIZE, endpoint_of
from ..schemas import BODY_METHODS, HTTP_METHODS, PING_SIZE_MAX, TAG, CheckIn, ImportIn, clean_check, clean_tags
from ..security import encrypt_json

router = APIRouter(prefix="/api", tags=["import"])
CF_PREFIX = "cf_"  # sleutels die de ClusterForge-sync zelf zet (clusterforge_sync.MARK, CF_TAGS, ...)

# Velden in een homepage.dev-widget die geheim zijn en dus versleuteld bewaard worden.
SECRET_FIELDS = {"key", "password", "token", "apikey", "api_key", "secret", "tokensecret", "username"}


_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _clean_url(v) -> str | None:
    """Zoals ServiceIn: alleen http(s)-links, anders niets (geen javascript: en dergelijke)."""
    v = str(v).strip()[:500] if v else ""
    return v if v.lower().startswith(("http://", "https://")) else None


def _clean_icon(v) -> str | None:
    """Een icoonnaam (mdi-…, jellyfin.png), een pad of een http(s)-adres; geen ander schema."""
    v = str(v).strip()[:500] if v else ""
    if not v or (_SCHEME.match(v) and not v.lower().startswith(("http://", "https://"))):
        return None
    return v


def _homepage_service(name: str, item: dict) -> dict:
    item = item or {}
    svc = {
        "name": str(name)[:80],
        "url": item.get("href"),
        "icon": item.get("icon"),
        "description": (item.get("description") or None),
        "type": "link",
        "check": {},
        "config": {},
        "secrets": {},
    }
    if item.get("siteMonitor"):
        svc["check"] = {"type": "http", "target": item["siteMonitor"], "interval": 60}
    elif item.get("ping"):
        svc["check"] = {"type": "ping", "target": item["ping"], "interval": 60}
    widget = item.get("widget")
    if isinstance(widget, dict) and widget.get("type"):
        svc["type"] = str(widget["type"])[:40]
        for k, v in widget.items():
            if k == "type":
                continue
            (svc["secrets"] if k.lower() in SECRET_FIELDS else svc["config"])[k] = v
    for k in ("server", "container", "namespace", "app"):
        if k in item:
            svc["config"].setdefault("homepage", {})[k] = item[k]
    return svc


def is_hd_bookmark(body) -> bool:
    """Ronde 25 nr. 2: in bookmarks.yaml van homepage.dev is een bladwijzer {Naam: [{abbr, href, icon, description}]}:
    een lijst met één dict met href, waar een subgroep een lijst met {Naam: ...} is."""
    return isinstance(body, list) and len(body) == 1 and isinstance(body[0], dict) and "href" in body[0]


def _hd_bookmark(name: str, item: dict) -> dict:
    """Een bladwijzer wordt een gewone tegel zonder check. Alleen een http(s)-adres (geen javascript: of file:)."""
    icon = _clean_icon(item.get("icon"))
    return {"name": str(name)[:80], "url": _clean_url(item.get("href")), "icon": icon,
            "description": str(item.get("description") or "").strip()[:255] or None, "type": "link", "check": {},
            "config": {}, "secrets": {}}


def _too_big(n: int, most: int, what: str) -> HTTPException:
    return HTTPException(413,
                         f"Te groot voor één import: {n if n <= most else f'meer dan {most}'} {what}, hoogstens {most}."
                         " Splits het bestand.")


# Ronde 13 nr. 7: een grens op één import. Tienduizenden tegels maken het dashboard traag; zo'n bestand is een vergissing.
IMPORT_MAX_SERVICES = 2000
IMPORT_MAX_GROUPS = 300
IMPORT_MAX_PAGES = 50
WALK_DEPTH = 10


def _walk_homepage(entries, prefix: str, groups: list[tuple[str, list[dict]]], depth: int = 0,
                   count: list[int] | None = None) -> None:
    """homepage.dev: lijst van {Groep: [ {Service: {...}} | {Subgroep: [...]} ]}. Stopt bij de grens van één import
    (ook YAML met aliassen die naar zichzelf of duizendvoudig verwijzen)."""
    if depth > WALK_DEPTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Subgroepen dieper dan {WALK_DEPTH} niveaus")
    count = [0] if count is None else count  # tegels tot nu toe, over alle groepen
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        for group_name, items in entry.items():
            full = f"{prefix} / {group_name}" if prefix else str(group_name)
            services: list[dict] = []
            groups.append((full[:80], services))
            if len(groups) > IMPORT_MAX_GROUPS:
                raise _too_big(len(groups), IMPORT_MAX_GROUPS, "groepen")
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                for name, body in it.items():
                    if is_hd_bookmark(body):
                        services.append(_hd_bookmark(name, body[0]))
                        count[0] += 1
                        if count[0] > IMPORT_MAX_SERVICES:
                            raise _too_big(count[0], IMPORT_MAX_SERVICES, "tegels")
                    elif isinstance(body, list):
                        _walk_homepage([{name: body}], full, groups, depth + 1, count)
                    else:
                        services.append(_homepage_service(name, body))
                        count[0] += 1
                        if count[0] > IMPORT_MAX_SERVICES:
                            raise _too_big(count[0], IMPORT_MAX_SERVICES, "tegels")


# --- Uptime Kuma (ronde 11 nr. 1) ---------------------------------------------------------------------------------
# De back-up uit Kuma (Settings → Backup → Export, JSON): {"version": ..., "monitorList": [...]}. JSON is ook YAML, dus
# hetzelfde importvenster. Groepen uit Kuma (type "group") worden groepen; monitors zonder groep komen in "Uptime Kuma".
KUMA_PAGE = "Uptime Kuma"
KUMA_GROUP = "Uptime Kuma"
KUMA_DNS = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA", "PTR", "SOA")
# Ronde 13 nr. 9: json-query (de JSON-voorwaarde komt niet mee) en real-browser (laadt de pagina) worden een gewone
# HTTP-check op hetzelfde adres: beter dan geen check.
KUMA_HTTP = ("http", "keyword", "json-query", "real-browser")


def _kuma_int(v, default: int, lo: int, hi: int) -> int:
    try:
        return min(max(int(v), lo), hi)
    except (TypeError, ValueError):
        return default


# Ronde 17: de protocollen die hier nu ook bestaan. De verbindingsstring van Kuma heeft een wachtwoord: alleen host en
# poort komen mee.
KUMA_DB = {"redis": "redis", "postgres": "postgres", "mysql": "mysql", "mongodb": "mongodb"}


def _kuma_where(host: str, port) -> str:
    p = _kuma_int(port, 0, 0, 65535)
    return endpoint_of(host, p) if p else host


CHECK_TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?")


def _kuma_first(value) -> str:
    """Het eerste adres uit een lijst van Kuma (soms als JSON-tekst bewaard)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = [value]
    if not isinstance(value, list) or not value:
        return ""
    return str(value[0] or "").strip()[:500]


def _kuma_sqlserver(conn: str) -> str | None:
    """De server uit een verbindingsstring van SQL Server: Server=host,poort; of Data Source=tcp:host\\instantie."""
    for part in conn.split(";"):
        key, _, value = part.partition("=")
        if key.strip().lower() in ("server", "data source", "address", "addr"):
            value = value.strip().removeprefix("tcp:")
            host, _, port = value.partition(",")
            host = host.split("\\")[0].strip()
            if host and (not port.strip() or port.strip().isdigit()):
                where = _kuma_where(host, port.strip() or None)
                return where if CHECK_TARGET.fullmatch(where) else None
    return None


# GameDig-namen van spellen die de Source-query (A2S) spreken.
GAMEDIG_SOURCE = frozenset({
    "csgo", "counterstrike2", "cs2", "css", "cs16", "counterstrike16", "tf2", "teamfortress2", "garrysmod", "gmod",
    "rust", "arkse", "ark", "dayz", "left4dead", "left4dead2", "l4d", "l4d2", "hl2dm", "dod", "dods", "insurgency",
    "insurgencysandstorm", "squad", "valheim", "7d2d", "sevendaystodie", "conanexiles", "unturned", "projectzomboid",
    "spaceengineers", "theforest", "sonsoftheforest", "vrising", "palworld", "enshrouded", "satisfactory", "pixark",
    "killingfloor2", "mordhau", "postscriptum", "hell let loose", "hll", "nmrih", "pvkii", "synergy", "zps",
})


def _kuma_protocol(kind: str, m: dict, host: str) -> dict | None:
    if kind in KUMA_DB:
        try:
            parts = urlsplit(str(m.get("databaseConnectionString") or ""))
            where = endpoint_of(parts.hostname, parts.port) if parts.hostname and parts.port else parts.hostname
        except ValueError:
            where = None
        return {"type": KUMA_DB[kind], "target": where} if where else None
    if kind == "mqtt" and host:
        return {"type": "mqtt", "target": _kuma_where(host, m.get("port"))}
    if kind == "gamedig" and host and str(m.get("game") or "").lower() == "minecraft":
        return {"type": "minecraft", "target": _kuma_where(host, m.get("port"))}
    if kind == "gamedig" and host and str(m.get("game") or "").lower() in GAMEDIG_SOURCE:
        # Ronde 19 nr. 5: een spel dat A2S spreekt, wordt een gameserver-check (de poort van Kuma is de querypoort).
        return {"type": "steam", "target": _kuma_where(host, m.get("port"))}
    # Ronde 18 nr. 7: de soorten die er in ronde 18 bij kwamen.
    if kind == "sqlserver" and (where := _kuma_sqlserver(str(m.get("databaseConnectionString") or ""))):
        return {"type": "sqlserver", "target": where}
    if kind == "rabbitmq" and (node := _kuma_first(m.get("rabbitmqNodes"))):
        try:
            node_host = urlsplit(node if "://" in node else f"http://{node}").hostname
        except ValueError:
            node_host = None
        return {"type": "rabbitmq", "target": node_host} if node_host else None
    if kind == "kafka-producer" and (broker := _kuma_first(m.get("kafkaProducerBrokers"))):
        return {"type": "kafka", "target": broker} if CHECK_TARGET.fullmatch(broker) else None
    if kind == "steam" and host:
        return {"type": "steam", "target": _kuma_where(host, m.get("port"))}
    if kind == "snmp" and host:
        snmp = {"type": "snmp", "target": _kuma_where(host, m.get("port"))}
        if m.get("radiusPassword"):  # Kuma bewaart de community in dat veld
            snmp["community"] = str(m["radiusPassword"])[:64]
        if re.fullmatch(r"[0-2](\.\d{1,10}){1,40}", str(m.get("snmpOid") or "").strip()):
            snmp["oid"] = str(m["snmpOid"]).strip()
        if m.get("expectedValue"):
            snmp["expect"] = str(m["expectedValue"])[:255]
        if str(m.get("snmpVersion") or "") == "1":
            snmp["snmp_version"] = "1"
        return snmp
    if kind == "smtp" and host:
        smtp = {"type": "tcp", "target": f"{host}:{_kuma_int(m.get('port'), 25, 1, 65535)}"}
        security = str(m.get("smtpSecurity") or "").lower()
        if security in ("secure", "starttls"):
            smtp["tls"] = True
            if security == "starttls":
                smtp["starttls"] = "smtp"
            if m.get("ignoreTls"):
                smtp["insecure"] = True
        return smtp
    if kind == "websocket-upgrade" and str(m.get("url") or "").lower().startswith(("ws://", "wss://")):
        return {"type": "websocket", "target": str(m["url"]).strip()[:500],
                **({"insecure": True} if m.get("ignoreTls") else {})}
    return None


# Ronde 20 nr. 1: een json-query van Kuma (JSONata). Alleen een gewoon pad komt mee ($.a.b[0]), geen functies.
KUMA_JSON_PATH = re.compile(r"""^\$?[\w.\[\]'" -]{1,200}$""")


def _kuma_json(m: dict) -> dict:
    path = str(m.get("jsonPath") or "").strip()
    if not KUMA_JSON_PATH.match(path) or path == "$":
        return {}
    out = {"json_path": path}
    op = str(m.get("jsonPathOperator") or "==").strip()
    value = m.get("expectedValue")
    if op == "==" and value not in (None, ""):
        out["json_value"] = str(value).lower() if isinstance(value, bool) else str(value)[:200]
    return out


# Ronde 20 nr. 3: de rest van een HTTP-monitor. Kuma's httpBodyEncoding: json, form of xml (hier: tekst).
KUMA_BODY = {"json": "json", "form": "form", "xml": "text"}


def kuma_headers(raw) -> tuple[dict[str, str], list[str]]:
    """(headers die meekomen, namen die wegvallen). Kuma bewaart ze als JSON-tekst. Een header met een geheim (Authorization,
    een token, een cookie) of een die de check niet aanvaardt, valt weg."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}, ["headers (geen geldige JSON)"]
    if not isinstance(raw, dict):
        return {}, []
    keep: dict[str, str] = {}
    lost: list[str] = []
    for k, v in raw.items():
        try:
            CheckIn.model_validate({"type": "http", "headers": {str(k): str(v)}})
        except ValueError:
            lost.append(str(k)[:64])
            continue
        if len(keep) < 10:
            keep[str(k)] = str(v)
    return keep, lost


def _kuma_request(m: dict) -> dict:
    out: dict = {}
    body = m.get("body")
    if isinstance(body, str) and body.strip() and str(m.get("method") or "GET").upper() in BODY_METHODS:
        out["body"] = body[:4000]
        out["body_type"] = KUMA_BODY.get(str(m.get("httpBodyEncoding") or "json").lower(), "json")
    headers, _ = kuma_headers(m.get("headers"))
    if headers:
        out["headers"] = headers
    try:
        timeout = round(float(m["timeout"]))
        if 1 <= timeout <= 60:
            out["timeout"] = timeout
    except (KeyError, TypeError, ValueError):
        pass
    if str(m.get("maxredirects")) == "0":
        out["follow_redirects"] = False
    if m.get("cacheBust"):
        out["cache_bust"] = True
    return out


def _kuma_timing(m: dict, interval: int) -> dict:
    """Sneller opnieuw bij twijfel (retryInterval, in seconden) en herinneringen (resendInterval: elke zoveel checks)."""
    out: dict = {}
    retry = _kuma_int(m.get("retryInterval"), 0, 0, 86400)
    if 15 <= retry < interval:
        out["retry_interval"] = retry
    resend = _kuma_int(m.get("resendInterval"), 0, 0, 10**6)
    if resend:
        out["remind_hours"] = min(max(-(-resend * interval // 3600), 1), 168)
    return out


# Ronde 20 nr. 4: aanmelding in Kuma (authMethod). Wachtwoorden en sleutels komen nooit mee in een check.
KUMA_AUTH = {"basic": "aanmelding (basic auth)", "ntlm": "aanmelding (NTLM)",
             "oauth2-cc": "aanmelding (OAuth2 client credentials)", "mtls": "clientcertificaat (mTLS)"}


def kuma_lost(m: dict) -> list[str]:
    """Wat er van een monitor niet meekomt en je zelf moet nakijken: aanmelding, headers met een geheim, een
    JSON-voorwaarde die hier niet bestaat."""
    if str(m.get("type") or "") not in KUMA_HTTP:
        return []
    out = []
    auth = str(m.get("authMethod") or "").lower()
    if auth in KUMA_AUTH:
        out.append(KUMA_AUTH[auth])
    elif m.get("basic_auth_user") or m.get("basic_auth_pass"):
        out.append(KUMA_AUTH["basic"])
    if auth != "mtls" and (m.get("tlsCert") or m.get("tlsKey")):
        out.append(KUMA_AUTH["mtls"])
    _, dropped = kuma_headers(m.get("headers"))
    if dropped:
        out.append("headers " + ", ".join(dropped[:5]) + (" en meer" if len(dropped) > 5 else ""))
    if m.get("type") == "json-query":
        path = str(m.get("jsonPath") or "").strip()
        op = str(m.get("jsonPathOperator") or "==").strip()
        if path and not _kuma_json(m):
            out.append(f"JSON-expressie {path[:60]}")
        elif op != "==":
            out.append(f"JSON-voorwaarde {op} (hier alleen gelijk aan)")
    return out


def kuma_check(m: dict) -> dict | None:
    """De check voor één Kuma-monitor, of None als dat soort hier niet bestaat (dan wordt het een gewone link)."""
    kind = str(m.get("type") or "")
    check: dict = {"interval": _kuma_int(m.get("interval"), 60, 15, 86400),
                   "down_after": _kuma_int(m.get("maxretries"), 0, 0, 9) + 1}
    if m.get("active") is False or m.get("active") == 0:
        check["paused"] = True
    check.update(_kuma_timing(m, check["interval"]))
    if m.get("upsideDown") and kind != "push":
        check["invert"] = True
    if kind in KUMA_HTTP:
        check.update(type="http", target=_clean_url(m.get("url")))
        if m.get("ignoreTls"):
            check["insecure"] = True
        if str(m.get("method") or "").upper() in HTTP_METHODS:
            check["method"] = str(m["method"]).upper()
        codes = [str(c) for c in (m.get("accepted_statuscodes") or []) if str(c) != "200-299"]
        if codes:
            check["accept"] = ",".join(codes)
        check.update(_kuma_request(m))
        if kind == "json-query":
            check.update(_kuma_json(m))
        if kind == "keyword" and m.get("keyword"):
            check["keyword"] = str(m["keyword"])[:200]
            if m.get("invertKeyword"):
                check["keyword_absent"] = True
            check["keyword_case"] = True  # in Kuma is het woord altijd hoofdlettergevoelig
        return check
    host = str(m.get("hostname") or "").strip()
    if kind == "port" and host and m.get("port"):
        return {**check, "type": "tcp", "target": f"{host}:{m['port']}"}
    if kind == "ping" and host:
        # Ronde 21 nr. 5: pakketgrootte en (Kuma 2.0) het aantal pakketten; de standaard laat het veld weg.
        size = _kuma_int(m.get("packetSize"), PING_SIZE, 1, PING_SIZE_MAX)
        count = _kuma_int(m.get("ping_count"), PING_COUNT, 1, 10)
        return {**check, "type": "ping", "target": host, **({"ping_size": size} if size != PING_SIZE else {}),
                **({"ping_count": count} if count != PING_COUNT else {})}
    if kind == "dns" and host:
        check.update(type="dns", target=host)
        if str(m.get("dns_resolve_type") or "A").upper() in KUMA_DNS[1:]:
            check["record"] = str(m["dns_resolve_type"]).upper()
        server = str(m.get("dns_resolve_server") or "").split(",")[0].strip()
        if server:
            check["dns_server"] = server
        port = _kuma_int(m.get("port"), 53, 1, 65535)
        if port != 53:
            check["dns_port"] = port
        return check
    proto = _kuma_protocol(kind, m, host)
    if proto:
        return {**check, **proto}
    if kind == "push":
        # Een nieuw push-adres (de tokens van Kuma komen niet mee): zie de details van de tegel.
        check["down_after"] = 1
        return {**check, "type": "push", "interval": max(check["interval"], 60)}
    return None


# Ronde 17 nr. 6: de meldingen van Kuma per monitor. Het veld met het adres verschilt per soort.
KUMA_HOOK_FIELDS = {"webhook": "webhookURL", "discord": "discordWebhookUrl", "slack": "slackwebhookURL",
                    "mattermost": "mattermostWebhookUrl", "rocket.chat": "rocketwebhookURL", "teams": "webhookUrl",
                    "googlechat": "googleChatWebhookURL"}


def kuma_notifications(data: dict) -> dict:
    """{id: (soort, adres)} uit notificationList; config is daar een JSON-tekst."""
    out = {}
    for n in data.get("notificationList") or []:
        if not isinstance(n, dict) or n.get("active") in (False, 0):
            continue
        cfg = n.get("config")
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except ValueError:
                cfg = {}
        cfg = cfg if isinstance(cfg, dict) else {}
        kind = str(cfg.get("type") or n.get("type") or "").lower()
        out[n.get("id")] = (kind, str(cfg.get(KUMA_HOOK_FIELDS.get(kind, "")) or "").strip() or None)
    return out


def kuma_alerts(m: dict, notifs: dict) -> dict:
    """De meldingen van één monitor: ntfy wordt "ook meteen via ntfy", de eerste webhook (Discord, Slack, ...) de
    webhook van de check. Een adres dat de check niet aanvaardt, valt weg."""
    ids = m.get("notificationIDList") or {}
    ids = [k for k, on in ids.items() if on] if isinstance(ids, dict) else list(ids) if isinstance(ids, list) else []
    out: dict = {}
    for i in ids:
        kind, url = notifs.get(i) or notifs.get(_kuma_int(i, -1, -1, 10**9)) or (None, None)
        if kind == "ntfy":
            out["notify"] = "ntfy"
        elif url and "webhook" not in out:
            try:
                if CheckIn.model_validate({"type": "ping", "webhook": url}).webhook:
                    out["webhook"] = url
            except ValueError:
                pass
    return out


def kuma_tags(m: dict) -> list[str]:
    """Ronde 21 nr. 3: de tags van een Kuma-monitor, als naam of naam:waarde. Wat hier geen geldige tag is, valt weg."""
    raw = m.get("tags") if isinstance(m.get("tags"), list) else []
    out = []
    for t in raw:
        if isinstance(t, dict):
            name, value = str(t.get("name") or "").strip(), str(t.get("value") or "").strip()
            out.append(f"{name}:{value}" if name and value else name)
        elif isinstance(t, str):
            out.append(t)
    return clean_tags(out)


def parse_kuma(data: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    raw = data.get("monitorList") or []
    if isinstance(raw, list) and len(raw) > IMPORT_MAX_SERVICES + IMPORT_MAX_GROUPS:
        raise _too_big(len(raw), IMPORT_MAX_SERVICES + IMPORT_MAX_GROUPS, "monitors")
    monitors = [m for m in raw if isinstance(m, dict) and m.get("name")]
    names = {m.get("id"): str(m["name"])[:80] for m in monitors if m.get("type") == "group"}
    notifs = kuma_notifications(data)
    groups: dict[str, list[dict]] = {}
    for m in monitors:
        if m.get("type") == "group":
            continue
        check = kuma_check(m)
        svc = {"name": str(m["name"])[:80], "description": (str(m.get("description") or "")[:255] or None),
               "url": _clean_url(m.get("url")) if m.get("type") in KUMA_HTTP else None, "secrets": {},
               "tags": kuma_tags(m)}
        if check is not None:
            svc["check"] = {**check, **kuma_alerts(m, notifs)}
            if lost := kuma_lost(m):
                svc["lost"] = lost
        else:
            svc["kuma_type"] = str(m.get("type") or "?")
        groups.setdefault(names.get(m.get("parent"), KUMA_GROUP), []).append(svc)
    if not groups:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen monitors in deze back-up van Uptime Kuma")
    return [(KUMA_PAGE, list(groups.items()))]


def parse_import(text: str) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    """Geeft [(paginanaam of "", [(groepnaam, [service])])] terug, binnen de grenzen van één import."""
    pages = _parse_import(text)
    n_groups = sum(len(groups) for _, groups in pages)
    n_services = sum(len(svcs) for _, groups in pages for _, svcs in groups)
    for n, most, what in ((len(pages), IMPORT_MAX_PAGES, "pagina's"), (n_groups, IMPORT_MAX_GROUPS, "groepen"),
                          (n_services, IMPORT_MAX_SERVICES, "tegels")):
        if n > most:
            raise _too_big(n, most, what)
    return pages


# --- Dashy (ronde 14 nr. 4) -----------------------------------------------------------------------------------------
# conf.yml van Dashy: {"pageInfo": ..., "appConfig": {...}, "sections": [{"name", "items": [{"title", "url", ...}]}]}.
# Elke section wordt een groep. statusCheck (per tegel, of voor alles in appConfig) wordt een HTTP-check. Extra pagina's
# van Dashy (pages: [{name, path}]) staan in andere bestanden: die importeer je apart.


def _dashy_icon(v) -> str | None:
    """hl-, si-, mdi- en sh- zoals hier (hl- = dashboard-icons); een adres blijft; favicon, Font Awesome en emoji niet."""
    v = str(v or "").strip()
    if v.startswith("hl-"):
        return v[3:] or None
    if v.startswith(("si-", "mdi-", "sh-", "http://", "https://")):
        return v
    return None


def _dashy_service(item: dict, status_all: bool) -> dict | None:
    name = str(item.get("title") or item.get("name") or "").strip()
    if not name:
        return None
    url = item.get("url")
    svc = {"name": name[:80], "url": url, "icon": _dashy_icon(item.get("icon")),
           "description": (str(item.get("description") or "")[:255] or None), "type": "link", "check": {},
           "config": {}, "secrets": {}, "tags": clean_tags(item.get("tags") or [])}
    on = item.get("statusCheck")
    target = item.get("statusCheckUrl") or url
    if (on if on is not None else status_all) and target:
        check = {"type": "http", "target": target, "interval": 60}
        if item.get("statusCheckAllowInsecure"):
            check["insecure"] = True
        codes = str(item.get("statusCheckAcceptCodes") or "").strip()
        if codes:
            check["accept"] = codes
        svc["check"] = check
    return svc


def parse_dashy(data: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    app = data.get("appConfig") if isinstance(data.get("appConfig"), dict) else {}
    status_all = bool(app.get("statusCheck"))
    raw = data.get("sections") or []
    if not isinstance(raw, list):
        raw = []
    if len(raw) > IMPORT_MAX_GROUPS:
        raise _too_big(len(raw), IMPORT_MAX_GROUPS, "groepen")
    groups, n = [], 0
    for sec in raw:
        if not isinstance(sec, dict):
            continue
        services = []
        for it in sec.get("items") or []:
            if not isinstance(it, dict):
                continue
            # subItems (Dashy 2): elk een eigen tegel in dezelfde groep.
            for x in [it, *(s for s in (it.get("subItems") or []) if isinstance(s, dict))]:
                svc = _dashy_service(x, status_all)
                if svc:
                    services.append(svc)
                    n += 1
                    if n > IMPORT_MAX_SERVICES:
                        raise _too_big(n, IMPORT_MAX_SERVICES, "tegels")
        groups.append((str(sec.get("name") or "Dashy")[:80], services))
    if not groups:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen sections in deze conf.yml van Dashy")
    title = (data.get("pageInfo") or {}).get("title") if isinstance(data.get("pageInfo"), dict) else None
    return [(str(title or "Dashy")[:80], groups)]


# --- Homarr (ronde 22 nr. 5) ---------------------------------------------------------------------------------------
# De config van een bord in Homarr 0.x (data/configs/<naam>.json): {"categories": [{"id", "name"}], "apps": [{"name",
# "url", "behaviour": {"externalUrl"}, "network": {"enabledStatusChecker", "statusCodes"}, "appearance": {"iconUrl"},
# "area": {"type": "category", "properties": {"id"}}}]}. url is het adres binnen (de statuscheck), externalUrl wat je
# aanklikt.
HOMARR = "Homarr"
_HOMARR_ICON = re.compile(r"dashboard-icons(?:@[^/]+)?/(?:png|svg|webp)/([a-z0-9._-]+?)\.(?:png|svg|webp)$", re.I)


def is_homarr(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("apps"), list) and (
        "categories" in data or "wrappers" in data or "schemaVersion" in data)


def _homarr_icon(v) -> str | None:
    """Een icoon van dashboard-icons wordt zijn naam (zoals hier); een ander http(s)-adres blijft, een pad op de
    Homarr-server niet."""
    v = str(v or "").strip()
    if m := _HOMARR_ICON.search(v):
        return m.group(1).lower()
    return v[:500] if v.lower().startswith(("http://", "https://")) else None


def _homarr_service(app: dict) -> dict | None:
    name = str(app.get("name") or "").strip()
    if not name:
        return None
    behaviour = app.get("behaviour") if isinstance(app.get("behaviour"), dict) else {}
    network = app.get("network") if isinstance(app.get("network"), dict) else {}
    appearance = app.get("appearance") if isinstance(app.get("appearance"), dict) else {}
    inner = _clean_url(app.get("url"))
    url = _clean_url(behaviour.get("externalUrl")) or inner
    svc = {"name": name[:80], "url": url, "icon": _homarr_icon(appearance.get("iconUrl")), "type": "link",
           "check": {}, "config": {}, "secrets": {}}
    if network.get("enabledStatusChecker") and inner:
        check = {"type": "http", "target": inner, "interval": 60}
        codes = [str(c) for c in network.get("statusCodes") or [] if str(c).isdigit() and str(c) != "200"]
        if codes:
            check["accept"] = ",".join(codes[:20])
        svc["check"] = check
    return svc


def parse_homarr(data: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    cats = {c.get("id"): str(c.get("name") or HOMARR)[:80] for c in data.get("categories") or []
            if isinstance(c, dict)}
    order = [c.get("id") for c in sorted((c for c in data.get("categories") or [] if isinstance(c, dict)),
                                         key=lambda c: _kuma_int(c.get("position"), 0, 0, 10**6))]
    apps = data.get("apps") or []
    if len(apps) > IMPORT_MAX_SERVICES:
        raise _too_big(len(apps), IMPORT_MAX_SERVICES, "tegels")
    groups: dict[str, list[dict]] = {}
    for a in apps:
        if not isinstance(a, dict):
            continue
        area = a.get("area") if isinstance(a.get("area"), dict) else {}
        props = area.get("properties") if isinstance(area.get("properties"), dict) else {}
        group = cats.get(props.get("id"), HOMARR) if area.get("type") == "category" else HOMARR
        if svc := _homarr_service(a):
            groups.setdefault(group, []).append(svc)
    if not groups:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen apps in deze config van Homarr")
    if len(groups) > IMPORT_MAX_GROUPS:
        raise _too_big(len(groups), IMPORT_MAX_GROUPS, "groepen")
    rank = {cats[i]: n for n, i in enumerate(order) if i in cats}
    named = sorted(groups.items(), key=lambda kv: (kv[0] != HOMARR, rank.get(kv[0], 10**6)))
    cfg = data.get("configProperties") if isinstance(data.get("configProperties"), dict) else {}
    return [(str(cfg.get("name") or HOMARR)[:80], named)]


# --- Glance (ronde 23 nr. 4) ---------------------------------------------------------------------------------------
# glance.yml: pages: [{name, columns: [{widgets: [...]}]}]. Een widget *monitor* heeft sites (title, url, check-url,
# icon, allow-insecure, alt-status-codes) en wordt een groep met checks; *bookmarks* heeft groups met links (title,
# url, icon). Widgets *group* en *split-column* bevatten zelf widgets.
GLANCE_ICON = {"si:": "si-", "mdi:": "mdi-", "sh:": "sh-", "di:": ""}


def is_glance(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("pages"), list) and any(
        isinstance(p, dict) and isinstance(p.get("columns"), list) for p in data["pages"])


def _glance_icon(v) -> str | None:
    v = str(v or "").strip().removeprefix("auto-invert ").strip()
    for pre, ours in GLANCE_ICON.items():
        if v.lower().startswith(pre):
            return (ours + v[len(pre):].strip())[:500] or None
    return v[:500] if v.lower().startswith(("http://", "https://")) else None


def _glance_widgets(widgets, depth: int = 0):
    """Alle widgets, ook die in een group of split-column (hoogstens een paar niveaus diep)."""
    for w in widgets if isinstance(widgets, list) else []:
        if not isinstance(w, dict):
            continue
        yield w
        if depth < 3 and isinstance(w.get("widgets"), list):
            yield from _glance_widgets(w["widgets"], depth + 1)


def _glance_site(site: dict, monitor: bool) -> dict | None:
    name = str(site.get("title") or "").strip()
    url = _clean_url(site.get("url"))
    if not name:
        return None
    svc = {"name": name[:80], "url": url, "icon": _glance_icon(site.get("icon")), "type": "link", "check": {},
           "config": {}, "secrets": {}}
    target = _clean_url(site.get("check-url")) or url
    if monitor and target and not site.get("error-url"):
        check = {"type": "http", "target": target, "interval": 60}
        if site.get("allow-insecure"):
            check["insecure"] = True
        codes = [str(c) for c in site.get("alt-status-codes") or [] if str(c).isdigit()]
        if codes:
            check["accept"] = ",".join(codes[:20])
        svc["check"] = check
    return svc


def parse_glance(data: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    pages, n, n_groups = [], 0, 0
    for p in data["pages"][:IMPORT_MAX_PAGES]:
        if not isinstance(p, dict):
            continue
        groups: list[tuple[str, list[dict]]] = []
        widgets = [w for c in p.get("columns") or [] if isinstance(c, dict) for w in _glance_widgets(c.get("widgets"))]
        for w in widgets:
            kind = str(w.get("type") or "")
            if kind == "monitor":
                sets = [(str(w.get("title") or "Monitor"), w.get("sites"), True)]
            elif kind == "bookmarks":
                sets = [(str(g.get("title") or w.get("title") or "Bladwijzers"), g.get("links"), False)
                        for g in w.get("groups") or [] if isinstance(g, dict)]
            else:
                continue
            for title, items, monitor in sets:
                svcs = [x for x in (_glance_site(i, monitor) for i in items or [] if isinstance(i, dict)) if x]
                if not svcs:
                    continue
                n += len(svcs)
                n_groups += 1
                if n > IMPORT_MAX_SERVICES:
                    raise _too_big(n, IMPORT_MAX_SERVICES, "tegels")
                if n_groups > IMPORT_MAX_GROUPS:
                    raise _too_big(n_groups, IMPORT_MAX_GROUPS, "groepen")
                groups.append((title[:80], svcs))
        if groups:
            pages.append((str(p.get("name") or "Glance")[:80], groups))
    if not pages:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen monitor- of bookmarks-widgets in deze glance.yml")
    return pages


# --- Homer (ronde 24 nr. 3) ---------------------------------------------------------------------------------------
# config.yml van Homer: {"title", "services": [{"name", "icon", "items": [{"name", "url", "logo", "icon", "subtitle",
# "tag", "type", "endpoint"}]}]}. Elke groep onder services wordt een groep. type Ping (een "smart card" die het adres
# pingt) wordt een HTTP-check; een logo dat een adres is blijft, een pad in Homer (assets/...) en Font Awesome niet.
HOMER = "Homer"


def is_homer(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("services"), list) and any(
        isinstance(g, dict) and isinstance(g.get("items"), list) for g in data["services"])


def _homer_service(item: dict) -> dict | None:
    name = str(item.get("name") or "").strip()
    if not name:
        return None
    url = _clean_url(item.get("url"))
    logo = str(item.get("logo") or "").strip()
    svc = {"name": name[:80], "url": url, "icon": logo[:500] if logo.lower().startswith(("http://", "https://")) else None,
           "description": str(item.get("subtitle") or "").strip()[:255] or None, "type": "link", "check": {},
           "config": {}, "secrets": {}, "tags": clean_tags([item["tag"]] if isinstance(item.get("tag"), str) else [])}
    target = _clean_url(item.get("endpoint")) or url
    if str(item.get("type") or "").lower() == "ping" and target:
        svc["check"] = {"type": "http", "target": target, "interval": 60}
    return svc


def parse_homer(data: dict) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    raw = data["services"]
    if len(raw) > IMPORT_MAX_GROUPS:
        raise _too_big(len(raw), IMPORT_MAX_GROUPS, "groepen")
    groups, n = [], 0
    for g in raw:
        if not isinstance(g, dict):
            continue
        svcs = [x for x in (_homer_service(i) for i in g.get("items") or [] if isinstance(i, dict)) if x]
        n += len(svcs)
        if n > IMPORT_MAX_SERVICES:
            raise _too_big(n, IMPORT_MAX_SERVICES, "tegels")
        if svcs:
            groups.append((str(g.get("name") or HOMER)[:80], svcs))
    if not groups:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen items onder services in deze config.yml van Homer")
    return [(str(data.get("title") or HOMER)[:80], groups)]


# --- Bladwijzers (ronde 15 nr. 1) ---------------------------------------------------------------------------------
# Het HTML-bestand dat Firefox, Chrome en Edge exporteren (Netscape-formaat): <DT><H3>map</H3><DL> ... <DT><A HREF>.
# Elke map (met zijn pad) wordt een groep; bladwijzers buiten een map komen in "Bladwijzers". Alleen http(s).


def is_bookmarks(text: str) -> bool:
    head = text.lstrip()[:400].lower()
    return head.startswith("<!doctype netscape-bookmark-file") or (head.startswith("<") and "<dl" in text[:4000].lower())


class _Bookmarks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.path: list[str] = []
        self.pending: str | None = None  # de naam van een map, tot zijn <DL> opent
        self.groups: dict[str, list[dict]] = {}
        self.n = 0
        self._text: list[str] | None = None
        self._kind = ""
        self._attrs: dict = {}

    def handle_starttag(self, tag, attrs):
        if tag == "dl":
            if self.pending is not None:
                self.path.append(self.pending)
                self.pending = None
            elif self.path or self.n or self.groups:
                self.path.append("")  # een lijst zonder map: hoort bij de map erboven
            if len(self.path) > WALK_DEPTH:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Mappen dieper dan {WALK_DEPTH} niveaus")
        elif tag in ("h3", "a"):
            self._kind, self._attrs, self._text = tag, dict(attrs), []

    def handle_data(self, data):
        if self._text is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "dl":
            if self.path:
                self.path.pop()
        elif tag == self._kind and self._text is not None:
            text = " ".join("".join(self._text).split())
            if tag == "h3":
                self.pending = text or "Map"
            else:
                self._bookmark(text)
            self._text, self._kind = None, ""

    def _bookmark(self, title: str):
        href = str(self._attrs.get("href") or "").strip()
        if not href.lower().startswith(("http://", "https://")):
            return
        group = " / ".join(p for p in self.path if p) or "Bladwijzers"
        icon = str(self._attrs.get("icon_uri") or "")
        self.groups.setdefault(group[:80], []).append({
            "name": (title or urlsplit(href).hostname or href)[:80], "url": href,
            "icon": icon if icon.lower().startswith("https://") else None, "type": "link", "check": {},
            "config": {}, "secrets": {}})
        self.n += 1
        if self.n > IMPORT_MAX_SERVICES:
            raise _too_big(self.n, IMPORT_MAX_SERVICES, "tegels")
        if len(self.groups) > IMPORT_MAX_GROUPS:
            raise _too_big(len(self.groups), IMPORT_MAX_GROUPS, "groepen")


def parse_bookmarks(text: str) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    p = _Bookmarks()
    p.feed(text)
    p.close()
    if not p.groups:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen bladwijzers (http of https) in dit bestand")
    return [("", list(p.groups.items()))]


def _parse_import(text: str) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    if is_bookmarks(text):
        return parse_bookmarks(text)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Ongeldige YAML: {e}") from e
    if isinstance(data, dict) and "monitorList" in data:
        return parse_kuma(data)
    if isinstance(data, dict) and "sections" in data:
        return parse_dashy(data)
    if is_homarr(data):
        return parse_homarr(data)
    if is_glance(data):
        return parse_glance(data)
    if is_homer(data):
        return parse_homer(data)
    if isinstance(data, dict) and "pages" in data:
        pages = []
        raw = data.get("pages") or []
        # De grenzen al vóór het overlopen: een YAML met aliassen kan miljoenen keer dezelfde lijst geven.
        if isinstance(raw, list) and len(raw) > IMPORT_MAX_PAGES:
            raise _too_big(len(raw), IMPORT_MAX_PAGES, "pagina's")
        n_groups = n_services = 0
        for p in raw:
            if not isinstance(p, dict):
                continue
            gl = p.get("groups") or []
            n_groups += len(gl) if isinstance(gl, list) else 0
            n_services += sum(len(g.get("services") or []) for g in gl if isinstance(g, dict)
                              and isinstance(g.get("services"), list)) if isinstance(gl, list) else 0
            if n_groups > IMPORT_MAX_GROUPS:
                raise _too_big(n_groups, IMPORT_MAX_GROUPS, "groepen")
            if n_services > IMPORT_MAX_SERVICES:
                raise _too_big(n_services, IMPORT_MAX_SERVICES, "tegels")
        for p in raw:
            if not isinstance(p, dict):
                continue
            groups = [
                (str(g.get("name", "Groep"))[:80],
                 [{**s, "secrets": {}} for s in (g.get("services") or []) if isinstance(s, dict) and s.get("name")])
                for g in (p.get("groups") or []) if isinstance(g, dict)
            ]
            pages.append((str(p.get("name", "Import"))[:80], groups))
        return pages
    if isinstance(data, list):
        groups: list = []
        _walk_homepage(data, "", groups)
        return [("", groups)]
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Onbekend formaat: verwacht homepage.dev services.yaml, een eigen export, Uptime Kuma, Dashy, Homarr, Glance, Homer of bladwijzers (HTML)")


PREVIEW_MAX = 500


def preview_service(s: dict) -> dict:
    """Wat er van één service zou komen (ronde 12 nr. 5): de naam, de check (soort en doel) of waarom die wegvalt."""
    out: dict = {"name": str(s.get("name") or "?")[:80], "check": None, "skip": None}
    # Ronde 16 nr. 8: het icoon zoals het bewaard zou worden, om te zien of het klopt.
    if icon := _clean_icon(s.get("icon")):
        out["icon"] = icon
    # Ronde 21 nr. 3: de tags die meekomen (Kuma, Dashy, een eigen export).
    if tags := clean_tags(s.get("tags") or []):
        out["tags"] = tags
    if s.get("kuma_type"):
        out["skip"] = f"Kuma-soort {s['kuma_type']} kent het dashboard niet: alleen een tegel, zonder check"
        return out
    raw = s.get("check") if isinstance(s.get("check"), dict) else None
    try:
        check = clean_check(raw)
    except ValueError as e:
        out["skip"] = f"ongeldige check ({str(e)[:120]}): alleen een tegel"
        return out
    if check:
        out["check"] = f"{check['type']} {check.get('target') or ''}".strip()[:200]
        if s.get("lost"):
            out["lost"] = "niet mee: " + "; ".join(str(x) for x in s["lost"])[:300]
    elif raw:
        out["skip"] = "ongeldige check: alleen een tegel"
    return out


def _norm(v) -> str:
    """Een adres of doel om te vergelijken: zonder hoofdletters, spaties en / op het einde."""
    return str(v or "").strip().lower().rstrip("/")


def known_targets(services) -> set[str]:
    """Ronde 15 nr. 2: de adressen en checkdoelen die al op het dashboard staan."""
    out = set()
    for url, check in services:
        out.add(_norm(url))
        if isinstance(check, dict):
            out.add(_norm(check.get("target")))
    out.discard("")
    return out


def exists(s: dict, known: set[str]) -> bool:
    check = s.get("check") if isinstance(s.get("check"), dict) else {}
    return bool(({_norm(s.get("url")), _norm(check.get("target"))} - {""}) & known)


@router.post("/import/preview")
async def import_preview(data: ImportIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Toont wat een import zou maken, zonder iets te bewaren: pagina's, groepen en per service de check of waarom
    die wegvalt. Zo zie je bij een back-up van Uptime Kuma vooraf welke monitors niet meekomen."""
    parsed = parse_import(data.yaml)
    known = known_targets((await db.execute(select(Service.url, Service.check))).all())
    pages, n = [], 0
    for page_name, groups in parsed:
        gs = []
        for group_name, services in groups:
            rows = [{**preview_service(s), "exists": exists(s, known)} for s in services[:max(0, PREVIEW_MAX - n)]]
            n += len(services)
            gs.append({"name": group_name, "services": rows})
        pages.append({"name": page_name or None, "groups": gs})
    flat = [x for p in pages for g in p["groups"] for x in g["services"]]
    return {"pages": pages, "services": n, "checks": sum(1 for x in flat if x["check"]),
            "skipped": sum(1 for x in flat if x["skip"]), "existing": sum(1 for x in flat if x["exists"]),
            "lost": sum(1 for x in flat if x.get("lost")),
            "truncated": n > PREVIEW_MAX}


def without(parsed: list, skip: list[str]) -> list:
    """Ronde 13 nr. 10: laat de tegels weg die in de voorvertoning uitgevinkt zijn ("pagina.groep.tegel", dezelfde
    volgorde als de voorvertoning). Een groep die daardoor leeg wordt valt ook weg; een groep die al leeg was blijft."""
    off = set(skip)
    if not off:
        return parsed
    out = []
    for pi, (page_name, groups) in enumerate(parsed):
        gs = []
        for gi, (group_name, services) in enumerate(groups):
            keep = [s for si, s in enumerate(services) if f"{pi}.{gi}.{si}" not in off]
            if keep or not services:
                gs.append((group_name, keep))
        if gs:
            out.append((page_name, gs))
    return out


def import_config(raw) -> dict:
    """Ronde 22 nr. 8: de instellingen van een geïmporteerde tegel, zonder de merken van ClusterForge (cf_beheer,
    cf_tags, cf_key, cf_api, managed_by, ...). Die maakten een tegel uit een oude export stil "beheerd": dubbel met de echte, of weggehaald bij de
    volgende sync. Zonder merk neemt de sync zo'n tegel netjes over op naam. Geen dict: leeg."""
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if not str(k).startswith(CF_PREFIX) and k != "managed_by"}


@router.post("/import")
async def import_yaml(data: ImportIn, request: Request, sess: Session = Depends(current_session),
                      user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    parsed = without(parse_import(data.yaml), data.skip)
    if not parsed:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Niets aangevinkt: er is niets om te importeren")
    # Tegels met een integratie halen zelf iets op bij hun adres: van buitenaf is dat een actie (zie layout.py).
    if any(str(s.get("type") or "link") in REGISTRY for _, groups in parsed for _, svcs in groups for s in svcs):
        await outside.require(request, db, "acties", sess, user)
    page_pos = (await db.execute(select(func.coalesce(func.max(Page.position), -1)))).scalar_one() + 1
    target = await db.get(Page, data.page_id) if data.page_id else None
    n_groups = n_services = 0
    skipped: list[str] = []
    first_page: int | None = None  # ronde 15 nr. 3: daar springt het dashboard na de import naartoe
    for page_name, groups in parsed:
        page = target
        if page is None or page_name:
            page = Page(name=page_name or data.page_name or "Import", position=page_pos)
            page_pos += 1
            db.add(page)
            await db.flush()
        if first_page is None:
            first_page = page.id
        group_pos = (await db.execute(
            select(func.coalesce(func.max(Group.position), -1)).where(Group.page_id == page.id)
        )).scalar_one() + 1
        for group_name, services in groups:
            group = Group(page_id=page.id, name=group_name, position=group_pos)
            group_pos += 1
            db.add(group)
            await db.flush()
            n_groups += 1
            for pos, s in enumerate(services):
                try:
                    check = clean_check(s.get("check") if isinstance(s.get("check"), dict) else None)
                except ValueError:
                    check = {}
                if (s.get("check") and not check) or s.get("kuma_type"):
                    skipped.append(str(s["name"])[:80])
                db.add(Service(
                    group_id=group.id, position=pos, name=str(s["name"])[:80],
                    description=s.get("description"), url=_clean_url(s.get("url")), icon=_clean_icon(s.get("icon")),
                    type=s.get("type") or "link", check=check, config=import_config(s.get("config")),
                    notes=str(s["notes"])[:20000] if s.get("notes") else None,
                    tags=clean_tags(s.get("tags") or []),
                    secrets=encrypt_json(s.get("secrets") or {}),
                ))
                n_services += 1
    await audit(db, request, user, "import", groups=n_groups, services=n_services)
    await record_revision(db, user, f"Import: {n_groups} groepen, {n_services} services")
    await db.commit()
    out = {"groups": n_groups, "services": n_services, "page_id": first_page}
    if skipped:
        out["checks_skipped"] = skipped
    return out


def _export_check(check: dict | None) -> dict | None:
    """De check zonder het webhook-adres (Discord en Slack zetten de sleutel in het adres) en zonder de community van
    SNMP (ronde 18 nr. 6: een wachtwoord)."""
    return {k: v for k, v in check.items() if k not in ("webhook", "community")} if check else None


def _hd_service(s) -> dict:
    """Eén tegel als service van homepage.dev: href, description, icon, en de check als siteMonitor of ping."""
    out: dict = {}
    if s.url:
        out["href"] = s.url
    if s.description:
        out["description"] = s.description
    if s.icon:
        out["icon"] = s.icon
    check = s.check or {}
    if check.get("type") == "http" and (check.get("target") or s.url):
        out["siteMonitor"] = check.get("target") or s.url
    elif check.get("type") == "ping":
        host = check.get("target") or (urlsplit(s.url).hostname if s.url else None)
        if host:
            out["ping"] = host
    return {s.name: out}


def homepage_dev(pages) -> list:
    """Ronde 16 nr. 4: de pagina's als services.yaml van homepage.dev. Die kent geen pagina's: met meer dan één pagina
    heet elke groep "Pagina / Groep" (de import hier maakt daar weer groepen van). Geen integraties of geheimen."""
    many = len(pages) > 1
    return [{(f"{p.name} / {g.name}" if many else g.name): [_hd_service(s) for s in g.services]}
            for p in pages for g in p.groups]


def only_tag(pages, tag: str) -> list:
    """Ronde 24 nr. 2: alleen de tegels met deze tag (zoals in het zoekveld), in hun pagina's en groepen; lege groepen
    en pagina's vallen weg. Kopieën: de pagina's uit de database blijven ongemoeid."""
    def key(t) -> str:
        return "_".join(str(t).lower().split())
    want = key(tag.strip().lstrip("#"))
    out = []
    for p in pages:
        groups = [SimpleNamespace(name=g.name, services=[s for s in g.services
                                                         if any(key(t) == want for t in (s.tags or []))])
                  for g in p.groups]
        groups = [g for g in groups if g.services]
        if groups:
            out.append(SimpleNamespace(id=p.id, name=p.name, groups=groups))
    return out


def _dashy_item(s) -> dict:
    """Ronde 25 nr. 3: één tegel als item van Dashy. Een HTTP-check wordt statusCheck (met statusCheckUrl als hij een
    ander adres controleert); geen headers, webhooks, notities of geheimen."""
    out: dict = {"title": s.name}
    if s.description:
        out["description"] = s.description
    if s.icon:
        icon = str(s.icon)
        # Een naam uit dashboard-icons (plex, plex.svg) heet in Dashy hl-plex; mdi-, si-, sh- en adressen blijven.
        out["icon"] = icon if icon.startswith(("mdi-", "si-", "sh-", "http://", "https://", "/")) else (
            "hl-" + re.sub(r"\.(png|svg|webp)$", "", icon))
    if s.url:
        out["url"] = s.url
    check = s.check or {}
    if check.get("type") == "http" and not check.get("paused"):
        out["statusCheck"] = True
        if check.get("target") and check["target"] != s.url:
            out["statusCheckUrl"] = check["target"]
        if check.get("insecure"):
            out["statusCheckAllowInsecure"] = True
    if s.tags:
        out["tags"] = list(s.tags)
    return out


def dashy(pages) -> dict:
    """De pagina's als conf.yml van Dashy: elke groep een section (met meer pagina's: "Pagina / Groep")."""
    many = len(pages) > 1
    return {"pageInfo": {"title": pages[0].name if len(pages) == 1 else "Homepage"},
            "sections": [{"name": f"{p.name} / {g.name}" if many else g.name, "items": [_dashy_item(s) for s in g.services]}
                         for p in pages for g in p.groups]}


@router.get("/export", response_class=PlainTextResponse)
async def export_yaml(request: Request, page_id: int | None = None,
                      format: Literal["eigen", "homepage", "dashy"] = "eigen",
                      tag: str | None = Query(default=None, max_length=40),
                      user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Export zonder secrets: die blijven versleuteld in de database. Met page_id (ronde 14 nr. 5) alleen die pagina,
    in hetzelfde formaat: importeren zet ze als nieuwe pagina terug. format=homepage: services.yaml van homepage.dev
    (ronde 16 nr. 4). Elke export komt in de auditlog (ronde 16 nr. 6): wie haalde wanneer je hele indeling op."""
    pages = await load_pages(db)
    name = "homepage-export"
    if page_id is not None:
        pages = [p for p in pages if p.id == page_id]
        if not pages:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Pagina niet gevonden")
        slug = re.sub(r"[^a-z0-9]+", "-", pages[0].name.lower()).strip("-")[:40]
        name = f"homepage-{slug or 'pagina'}"
    if tag:
        if not TAG.match("_".join(tag.strip().lstrip("#").lower().split()) or "?"):  # ronde 24 nr. 7
            raise HTTPException(422, "Geen geldige tag: letters, cijfers en . : / + - _, hoogstens 32 tekens")
        pages = only_tag(pages, tag)
        if not pages:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen tegels met die tag")
        slug = re.sub(r"[^a-z0-9]+", "-", tag.lower()).strip("-")[:40]
        name = f"{name}-{slug or 'tag'}"
    await audit(db, request, user, "export", format=format, pages=len(pages),
                services=sum(len(g.services) for p in pages for g in p.groups),
                **({"page": pages[0].name[:80]} if page_id is not None else {}), **({"tag": tag[:40]} if tag else {}))
    await db.commit()
    if format == "dashy":
        fname = "conf" if name == "homepage-export" else name.replace("homepage-", "conf-", 1)
        return PlainTextResponse(
            yaml.safe_dump(dashy(pages), sort_keys=False, allow_unicode=True),
            headers={"Content-Disposition": f'attachment; filename="{fname}.yml"'})
    if format == "homepage":
        fname = "services" if name == "homepage-export" else name.replace("homepage-", "services-", 1)
        return PlainTextResponse(
            yaml.safe_dump(homepage_dev(pages), sort_keys=False, allow_unicode=True),
            headers={"Content-Disposition": f'attachment; filename="{fname}.yaml"'})
    doc = {
        "version": 1,
        "pages": [
            {
                "name": p.name,
                "groups": [
                    {
                        "name": g.name,
                        "services": [
                            {k: v for k, v in {
                                "name": s.name, "url": s.url, "icon": s.icon, "description": s.description,
                                "type": s.type, "check": _export_check(s.check), "config": s.config or None,
                                "notes": s.notes, "tags": list(s.tags or []),
                            }.items() if v not in (None, "", [])}
                            for s in g.services
                        ],
                    }
                    for g in p.groups
                ],
            }
            for p in pages
        ],
    }
    return PlainTextResponse(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        headers={"Content-Disposition": f'attachment; filename="{name}.yaml"'},
    )
