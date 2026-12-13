import ipaddress
import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CHECK_TYPES = ("http", "tcp", "ping", "dns", "push", "container", "api",
               # Ronde 17 (zoals Uptime Kuma): een protocol spreken, zie monitoring/protocols.py.
               "redis", "postgres", "mysql", "mqtt", "minecraft", "websocket", "mongodb",
               "rabbitmq", "sqlserver", "kafka", "steam", "snmp")
PROTOCOL_TYPES = CHECK_TYPES[7:]
# Soorten die hier draaien (niet in de worker met de database): die kunnen ook "traag" en omgekeerd.
LOCAL_TYPES = ("http", "tcp", "ping", "dns", *PROTOCOL_TYPES)
ACCEPT = re.compile(r"^\d{3}(-\d{3})?(,\d{3}(-\d{3})?)*$")
HEADER_NAME = re.compile(r"^[A-Za-z0-9-]{1,64}$")
# Wachtwoorden en sleutels horen niet in de check (die gaat naar de browser, de export en de versies):
# daarvoor is de check "API van de tegel", met de versleutelde sleutels van de tegel of uit API-beheer.
SECRET_HEADER = re.compile(r"auth|token|key|secret|cookie|session|pass", re.I)
# Daaraan herkent het dashboard zonder login je browser (zonderlogin._from_frontend). Wat het dashboard zelf verstuurt
# (checks, API's), stuurt ze nooit mee: anders doet een check die naar het dashboard wijst zich voor als jouw browser
# thuis, en die mag ook de terminal.
FRONTEND_HEADER = re.compile(r"^(x-requested-with|sec-fetch-[a-z0-9-]*)$", re.I)


def without_frontend_headers(headers: dict | None) -> dict:
    return {k: v for k, v in (headers or {}).items() if not FRONTEND_HEADER.match(str(k))}


def check_header_name(k: str) -> None:
    if FRONTEND_HEADER.match(k):
        raise ValueError(f"Header {k} kan niet: daaraan herkent het dashboard je browser")
CONTAINER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def blocked_webhook_ip(ip: str) -> bool:
    """Ronde 17 nr. 10: geen webhook naar link-local (169.254.169.254 is de metadata van een cloud) of naar het
    dashboard zelf (loopback, 0.0.0.0)."""
    try:
        a = ipaddress.ip_address(ip.strip("[]").split("%")[0])
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_link_local or a.is_loopback or a.is_unspecified


def blocked_webhook_host(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    return host == "localhost" or host.endswith(".localhost") or blocked_webhook_ip(host)


PING_SIZE_MAX = 65500
HTTP_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
BODY_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class CheckIn(BaseModel):
    """De instellingen van een check. Onbekende of foute waarden worden geweigerd: één kapotte check mocht vroeger
    de hele worker stilleggen."""

    model_config = ConfigDict(extra="forbid")

    type: Literal[CHECK_TYPES]
    target: str | None = Field(default=None, max_length=500)
    interval: int = Field(default=60, ge=15, le=86400)
    # Pas down na zoveel mislukte checks op rij (Kuma: retries + 1).
    down_after: int | None = Field(default=None, ge=1, le=10)
    # Bij twijfel (een mislukte check, nog niet down) sneller opnieuw kijken.
    retry_interval: int | None = Field(default=None, ge=15, le=86400)
    # Zolang down: elke zoveel uur een herinnering. 0 of leeg = nooit.
    remind_hours: int | None = Field(default=None, ge=0, le=168)
    # Gezond maar trager dan zoveel ms: het label "traag" op de tegel, niet down (ronde 9 nr. 4, zoals Gatus).
    slow_ms: int | None = Field(default=None, ge=1, le=60000)
    # ping: zoveel pakketten (standaard 3) en vanaf zoveel % verlies het label "verlies" (ronde 10 nr. 1).
    ping_count: int | None = Field(default=None, ge=1, le=10)
    loss_pct: int | None = Field(default=None, ge=1, le=100)
    # ping: grootte van de data per pakket in bytes, zoals ping -s (standaard 56; ronde 21 nr. 5, Kuma packetSize).
    ping_size: int | None = Field(default=None, ge=1, le=PING_SIZE_MAX)
    # push = hier en op je gsm, centrum = alleen hier, uit = alleen op de tijdlijn. ntfy = zoals push, en meteen via
    # ntfy (zoals een kritieke dienst) in plaats van pas in de dagelijkse samenvatting (ronde 17).
    notify: Literal["push", "ntfy", "centrum", "uit"] | None = None
    # Een eigen webhook voor deze check (ronde 17, zoals Kuma): down en weer bereikbaar als JSON (Discord, Slack,
    # Home Assistant, n8n). Het adres kan een geheim bevatten: het gaat niet mee in een export.
    webhook: str | None = Field(default=None, max_length=500)
    cert_notify: bool | None = None
    # Ronde 26 nr. 3: zoveel dagen voor het verloopt een melding (standaard 14); 3 dagen ervoor wordt het rood.
    cert_days: int | None = Field(default=None, ge=4, le=90)
    paused: bool | None = None
    # false = via de naam (DNS en NPM) checken, ook als NPM het IP erachter kent (monitoring/routes.py).
    direct: bool | None = None
    # http
    insecure: bool | None = None
    keyword: str | None = Field(default=None, max_length=200)
    keyword_absent: bool | None = None
    # Ronde 22 nr. 6: het woord met de juiste hoofdletters (zoals in Uptime Kuma); standaard maakt het niet uit.
    keyword_case: bool | None = None
    json_path: str | None = Field(default=None, max_length=200)
    json_value: str | None = Field(default=None, max_length=200)
    accept: str | None = Field(default=None, max_length=200)
    follow_redirects: bool | None = None
    # Ronde 20 nr. 5: een willekeurige parameter achter het adres, tegen een cache (Kuma 2.0: cache buster).
    cache_bust: bool | None = None
    # Down als de pagina naar een andere host doorverwijst (meestal de loginpagina van Authentik).
    same_host: bool | None = None  # oud: een doorverwijzing naar een andere host is nu altijd down
    redirect_ok: bool | None = None
    timeout: int | None = Field(default=None, ge=1, le=60)
    # Ronde 20 nr. 2: alle methodes zoals Kuma; een body bij POST, PUT, PATCH en DELETE.
    method: Literal[HTTP_METHODS] | None = None
    body: str | None = Field(default=None, max_length=4000)
    body_type: Literal["json", "form", "text"] | None = None
    headers: dict[str, str] | None = None
    # Een header in het antwoord die een waarde moet bevatten (ronde 11 nr. 3).
    header_name: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9-]{1,64}$")
    header_value: str | None = Field(default=None, max_length=200)
    # dns
    dns_server: str | None = Field(default=None, max_length=64)
    dns_port: int | None = Field(default=None, ge=1, le=65535)
    record: Literal["A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA", "PTR", "SOA"] | None = None
    # tcp: ook een TLS-handshake (LDAPS, SMTPS, IMAPS), met de vervaldatum van het certificaat (ronde 7 nr. 6).
    # tls_name: de naam op het certificaat als het doel een IP is; insecure (hierboven) slaat de controle over.
    tls: bool | None = None
    tls_name: str | None = Field(default=None, max_length=253, pattern=r"^[A-Za-z0-9*][A-Za-z0-9.*-]*$")
    # Eerst STARTTLS (ronde 8 nr. 2): SMTP op 587, IMAP op 143, POP3 op 110.
    starttls: Literal["smtp", "imap", "pop3"] | None = None
    expect: str | None = Field(default=None, max_length=255)
    # snmp (ronde 18 nr. 6): v2c, de community (gaat niet mee in een export) en een eigen OID (standaard sysUpTime).
    community: str | None = Field(default=None, max_length=64)
    oid: str | None = Field(default=None, max_length=128, pattern=r"^[0-2](\.\d{1,10}){1,40}$")
    # Ronde 19 nr. 4: v1 voor oude printers en UPS'en; standaard v2c.
    snmp_version: Literal["1", "2c"] | None = None
    # container (via de Portainer-tegel)
    portainer_id: int | None = None
    env: int | None = None
    container: str | None = Field(default=None, max_length=128)
    # api (de API van de tegel zelf, met zijn eigen sleutels)
    path: str | None = Field(default=None, max_length=500)
    # Omgekeerd (Kuma: upside down): gezond als het niet lukt, bv. een poort die dicht moet blijven.
    invert: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data):
        if isinstance(data, dict) and "expect_status" in data:
            data = dict(data)
            code = str(data.pop("expect_status") or "").strip()
            if code and not data.get("accept"):
                data["accept"] = code
        if isinstance(data, dict) and isinstance(data.get("json_value"), (int, float, bool)):
            data = {**data, "json_value": str(data["json_value"]).lower() if isinstance(data["json_value"], bool)
                    else str(data["json_value"])}
        return data

    @field_validator("target", "keyword", "json_path", "json_value", "body", "expect", "dns_server", "container",
                     "path", "accept", "header_value", "community", "oid")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("accept")
    @classmethod
    def _accept(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.replace(" ", "")
        if not ACCEPT.match(v):
            raise ValueError("Statuscodes als 200 of 200-299,401")
        for part in v.split(","):
            lo, _, hi = part.partition("-")
            if not 100 <= int(lo) <= 599 or (hi and not int(lo) <= int(hi) <= 599):
                raise ValueError(f"Statuscode {part} klopt niet")
        return v

    @field_validator("headers")
    @classmethod
    def _headers(cls, v: dict[str, str] | None) -> dict[str, str] | None:
        if not v:
            return None
        if len(v) > 10:
            raise ValueError("Hoogstens 10 headers")
        for k, val in v.items():
            if not HEADER_NAME.match(k) or k.lower() in ("host", "content-length"):
                raise ValueError(f"Header {k!r} kan niet")
            check_header_name(k)
            if SECRET_HEADER.search(k):
                raise ValueError(f"Header {k} lijkt geheim: gebruik de check 'API van de tegel' met een sleutel")
            if len(val) > 500 or "\n" in val or "\r" in val:
                raise ValueError(f"Waarde van header {k} is te lang of heeft een regeleinde")
        return v

    @field_validator("webhook")
    @classmethod
    def _webhook(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        try:
            parts = urlsplit(v)
            ok = parts.scheme in ("http", "https") and bool(parts.hostname) and not parts.username
        except ValueError:
            ok = False
        if not ok or any(c.isspace() for c in v):
            raise ValueError("Webhook is een adres dat begint met http:// of https:// (zonder gebruiker:wachtwoord@)")
        if blocked_webhook_host(parts.hostname):
            raise ValueError("Een webhook naar het dashboard zelf of naar een link-local adres (169.254.x.x) kan niet")
        return v

    @field_validator("dns_server")
    @classmethod
    def _dns_server(cls, v: str | None) -> str | None:
        if v:
            try:
                return str(ipaddress.ip_address(v))
            except ValueError:
                raise ValueError("DNS-server moet een IP-adres zijn") from None
        return v

    @field_validator("path")
    @classmethod
    def _path(cls, v: str | None) -> str | None:
        if v and (not v.startswith("/") or "://" in v or any(c.isspace() for c in v)):
            raise ValueError("Pad begint met / (bv. /api/v3/system/status)")
        return v

    @model_validator(mode="after")
    def _per_type(self):
        if self.type == "container":
            if not self.portainer_id or not self.container:
                raise ValueError("Kies een Portainer-tegel en een container")
            if not CONTAINER.match(self.container):
                raise ValueError("Containernaam klopt niet")
        if self.type not in ("tcp", "redis", "mqtt") and (self.tls or self.tls_name or self.starttls):
            self.tls, self.tls_name, self.starttls = None, None, None
        if self.type != "tcp":
            self.starttls = None
        if self.starttls and not self.tls:
            raise ValueError("STARTTLS hoort bij een TCP-check met TLS")
        if self.type == "tcp" and self.target:
            host, _, port = self.target.rpartition(":")
            if not host or not port.isdigit() or not 0 < int(port) < 65536:
                raise ValueError("Doel voor TCP is host:poort, bv. 192.168.40.10:22")
        if self.type in ("ping", "dns") and self.target and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:_\[\]-]*",
                                                                            self.target):
            raise ValueError("Doel is een hostnaam of IP-adres")
        if self.type == "websocket" and self.target and not self.target.lower().startswith(("ws://", "wss://")):
            raise ValueError("Doel voor een websocket begint met ws:// of wss://")
        if self.type in PROTOCOL_TYPES and self.type != "websocket" and self.target and not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]*(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?", self.target):
            raise ValueError("Doel is een host of host:poort, bv. 192.168.40.30 of 192.168.40.30:6380")
        if self.type == "http" and self.target and not self.target.lower().startswith(("http://", "https://")):
            raise ValueError("Doel voor HTTP begint met http:// of https://")
        if self.method == "HEAD" and (self.keyword or self.json_path):
            raise ValueError("Met HEAD komt er geen inhoud: kies GET om op een woord of JSON-veld te controleren")
        if self.type == "push" and self.interval < 60:
            raise ValueError("Een push-check verwacht hoogstens elke 60 s een signaal")
        if self.slow_ms and self.type not in LOCAL_TYPES:
            self.slow_ms = None
        if self.type not in LOCAL_TYPES:
            self.invert = None
        if self.type != "ping":
            self.ping_count = self.loss_pct = self.ping_size = None
        if self.type != "snmp":
            self.community = self.oid = self.snmp_version = None
        if self.type != "http":
            self.cache_bust = None
        if self.type != "http" or not self.keyword:
            self.keyword_case = None
        if self.type != "http" or not self.header_name:
            self.header_name = self.header_value = None
        if self.retry_interval and self.retry_interval > self.interval:
            self.retry_interval = None
        return self


TAG = re.compile(r"^[\w][\w .:/+-]{0,31}$")
MAX_TAGS = 10


def clean_tags(raw, strict: bool = False) -> list[str]:
    """Ronde 21 nr. 1: labels van een tegel. Spaties rond, dubbels (hoofdletters tellen niet) en lege weg; hoogstens
    MAX_TAGS van elk 32 tekens. strict: een fout label of te veel is een fout (het formulier), anders valt het weg
    (een import, oude gegevens)."""
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple)):
        if strict:
            raise ValueError("Tags zijn een lijst")
        return []
    out: list[str] = []
    seen: set[str] = set()
    for t in raw:
        t = " ".join(str(t).split()).lstrip("#") if isinstance(t, (str, int)) else ""
        if not t:
            continue
        if not TAG.match(t):
            if strict:
                raise ValueError(f"Tag {t[:40]!r}: letters, cijfers, spatie en . : / + - _, hoogstens 32 tekens")
            continue
        if t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append(t)
    if len(out) > MAX_TAGS:
        if strict:
            raise ValueError(f"Hoogstens {MAX_TAGS} tags per tegel")
        out = out[:MAX_TAGS]
    return out


def clean_check(check: dict | None) -> dict:
    """Een gecontroleerde check-dict om te bewaren, {} = geen check. Gooit ValueError bij foute waarden."""
    if not check or not check.get("type"):
        return {}
    try:
        return CheckIn.model_validate(check).model_dump(exclude_none=True)
    except ValidationError as e:
        err = e.errors()[0]
        where = ".".join(str(x) for x in err.get("loc", ()))
        msg = str(err.get("msg", "")).removeprefix("Value error, ")
        raise ValueError(f"check {where}: {msg}" if where else f"check: {msg}") from None


class PageIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=255)


class GroupIn(BaseModel):
    page_id: int
    name: str = Field(min_length=1, max_length=80)
    icon: str | None = Field(default=None, max_length=255)
    collapsed: bool = False


class ServiceIn(BaseModel):
    group_id: int
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=255)
    url: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=500)
    type: str = Field(default="link", max_length=40)
    check: dict = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)
    # None = ongewijzigd laten. Een sleutel met lege waarde wordt verwijderd.
    secrets: dict[str, str | None] | None = None
    parent_id: int | None = None
    notes: str | None = Field(default=None, max_length=20000)
    # API uit API-beheer; zonder dit veld blijft de huidige keuze staan.
    api_id: int | None = None
    # Ronde 21 nr. 1: labels; None = ongewijzigd laten.
    tags: list[str] | None = None

    @field_validator("tags", mode="before")
    @classmethod
    def _tags(cls, v):
        return None if v is None else clean_tags(v, strict=True)

    @field_validator("url")
    @classmethod
    def _url_scheme(cls, v: str | None) -> str | None:
        if v and not v.lower().startswith(("http://", "https://")):
            raise ValueError("URL moet met http:// of https:// beginnen")
        return v or None

    @field_validator("check", mode="before")
    @classmethod
    def _check(cls, v):
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("Check moet een object zijn")
        return clean_check(v)


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    group_id: int
    name: str
    description: str | None
    url: str | None
    icon: str | None
    position: int
    type: str
    check: dict
    config: dict
    parent_id: int | None = None
    maintenance_until: datetime | None = None
    notes: str | None = None
    api_id: int | None = None
    secret_keys: list[str] = []
    tags: list[str] = []

    @field_validator("tags", mode="before")
    @classmethod
    def _tags_out(cls, v):
        return clean_tags(v or [])


class GroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    page_id: int
    name: str
    icon: str | None
    position: int
    collapsed: bool
    services: list[ServiceOut]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    icon: str | None
    position: int
    groups: list[GroupOut]


class OrderIn(BaseModel):
    """Nieuwe volgorde na slepen. Groepen en services kunnen zo ook van ouder wisselen."""

    pages: list[int] | None = None
    groups: dict[int, list[int]] | None = None
    services: dict[int, list[int]] | None = None


class ImportIn(BaseModel):
    yaml: str = Field(max_length=2_000_000)
    # Ronde 13 nr. 7/10: tegels die je in de voorvertoning uitvinkte, als "pagina.groep.tegel" (volgnummers vanaf 0).
    skip: list[str] = Field(default_factory=list, max_length=5000)
    page_id: int | None = None
    page_name: str | None = Field(default=None, max_length=80)
