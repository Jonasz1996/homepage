"""Gedeelde basis voor de security-plugins (Jonas, 2026-12-08): WAN-blootstelling, IP-reputatie, CVE-radar,
dreigingsfeeds, certificaten en domein, actieve bans, en API-sleutels en verbruik.

Regels uit de vraag van Jonas, voor elke plugin:
- alles alleen lezen (GET), met een eigen cache en time-outs;
- faalt een API, dan blijft de laatste waarde staan, met "verouderd" en de fout (zonder sleutel of adres met sleutel);
- sleutels vult Jonas zelf in: versleuteld bewaard, nooit terug naar de browser (alleen de laatste 4 tekens), nooit in
  een log, een melding of een foutmelding;
- elke oproep telt mee in het verbruik per dienst (vandaag en deze maand, met de limieten uit de antwoordkoppen zoals
  X-RateLimit-*): dat toont de plugin "API-sleutels en verbruik".

Opslag in app_state: "sec:<naam>" voor de cache van een bron, "sec:verbruik" voor de tellers, en per plugin zijn
instellingen onder "sec:cfg:<plugin>"."""

import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from .config import tzinfo
from .db import ensure_state
from .models import AppState
from .security import decrypt, encrypt

TIMEOUT = 10.0
UA = "homepage-dashboard (read-only)"
USAGE_KEY = "sec:verbruik"
# Welke antwoordkoppen een limiet of het resterende quotum geven (kleine letters).
LIMIT_HEADERS = ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset", "ratelimit-limit",
                 "ratelimit-remaining", "ratelimit-reset", "retry-after", "x-ratelimit-limit-day",
                 "x-ratelimit-remaining-day", "x-ratelimit-limit-month", "x-ratelimit-remaining-month")


class ApiFout(Exception):
    """Een bron gaf geen bruikbaar antwoord. De tekst is veilig om te tonen (nooit een sleutel of adres met sleutel).
    geldig=False: de sleutel werd geweigerd (401/403)."""

    def __init__(self, msg: str, geldig: bool | None = None):
        super().__init__(msg)
        self.geldig = geldig


def make_client() -> httpx.AsyncClient:
    """Voor elke ophaling een eigen client zonder cookies (tests vervangen dit door een nep-API)."""
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": UA})


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def mask(secret: str | None) -> str:
    """Alleen de laatste 4 tekens, zodat je ziet welke sleutel het is."""
    s = (secret or "").strip()
    if not s:
        return ""
    return "••••" + (s[-4:] if len(s) > 8 else "")


# --- instellingen met geheime sleutels -------------------------------------------------------------------------

def cfg_key(plugin: str) -> str:
    return f"sec:cfg:{plugin}"


async def load_cfg(db: AsyncSession, plugin: str, defaults: dict) -> dict:
    st = await db.get(AppState, cfg_key(plugin))
    saved = dict(st.value or {}) if st else {}
    return {**defaults, **saved}


def secret(cfg: dict, name: str) -> str | None:
    enc = cfg.get(f"{name}_enc")
    if not enc:
        return None
    try:
        return decrypt(enc)
    except Exception:  # noqa: BLE001 - een andere secret.key: dan als niet ingesteld
        return None


def public(cfg: dict, secrets: tuple[str, ...]) -> dict:
    """De instellingen voor de browser: geen versleutelde waarden, per sleutel alleen of hij er is (gemaskeerd)."""
    out = {k: v for k, v in cfg.items() if not k.endswith("_enc")}
    for name in secrets:
        out[name] = mask(secret(cfg, name)) if cfg.get(f"{name}_enc") else ""
    return out


async def save_cfg(db: AsyncSession, plugin: str, values: dict, secrets: dict[str, str | None]) -> dict:
    """secrets: None = ongewijzigd, "" = wissen, anders de nieuwe sleutel (versleuteld bewaard)."""
    st = await ensure_state(db, cfg_key(plugin))
    value = {**(st.value or {}), **values}
    for name, new in secrets.items():
        if new is None:
            continue
        value[f"{name}_enc"] = encrypt(new.strip()) if new.strip() else None
    st.value = value
    return value


# --- verbruik per dienst ---------------------------------------------------------------------------------------

def _limits(headers: httpx.Headers) -> dict:
    return {h: headers[h][:40] for h in LIMIT_HEADERS if h in headers}


async def record(db: AsyncSession, dienst: str, *, ok: bool, geldig: bool | None = None, fout: str | None = None,
                 limiet: dict | None = None, now: datetime | None = None) -> None:
    """Eén oproep naar een dienst tellen (vandaag en deze maand, Brusselse tijd)."""
    now = now or now_utc()
    local = now.astimezone(tzinfo())
    day, month = local.date().isoformat(), local.strftime("%Y-%m")
    st = await ensure_state(db, USAGE_KEY)
    value = dict(st.value or {})
    d = dict(value.get(dienst) or {})
    if d.get("dag") != day:
        d["dag"], d["n_dag"] = day, 0
    if d.get("maand") != month:
        d["maand"], d["n_maand"] = month, 0
    d["n_dag"] = int(d.get("n_dag") or 0) + 1
    d["n_maand"] = int(d.get("n_maand") or 0) + 1
    d["laatst"] = now.isoformat()
    if ok:
        d["laatst_ok"] = now.isoformat()
        d["fout"] = None
    else:
        d["fout"] = (fout or "mislukt")[:200]
    if geldig is not None:
        d["geldig"] = geldig
    elif ok:
        d["geldig"] = True
    if limiet:
        d["limiet"] = limiet
    value[dienst] = d
    st.value = value


async def fetch(db: AsyncSession, dienst: str, url: str, *, headers: dict | None = None, params: dict | None = None,
                timeout: float = TIMEOUT, as_text: bool = False, ok_status: tuple[int, ...] = (),
                count: bool = True, method: str = "GET"):
    """GET (of HEAD: dan komen alleen de limietkoppen terug) naar een bron, met verbruik en veilige fouten. ok_status: statuscodes die geen fout zijn (bv. 404 =
    "niets bekend"); dan komt (status, None) terug."""
    try:
        async with make_client() as client:
            if method not in ("GET", "HEAD"):  # alleen lezen
                raise ValueError(method)
            r = await client.request(method, url, headers=headers or {}, params=params, timeout=timeout)
    except httpx.TimeoutException:
        if count:
            await record(db, dienst, ok=False, fout="time-out")
        raise ApiFout("time-out (geen antwoord)") from None
    except httpx.HTTPError as e:
        msg = "niet bereikbaar (firewall of DNS?)" if isinstance(e, httpx.ConnectError) else type(e).__name__
        if count:
            await record(db, dienst, ok=False, fout=msg)
        raise ApiFout(msg) from None
    limiet = _limits(r.headers)
    if r.status_code in ok_status:
        if count:
            await record(db, dienst, ok=True, limiet=limiet)
        return r.status_code, None
    if r.status_code in (401, 403):
        if count:
            await record(db, dienst, ok=False, geldig=False, fout=f"sleutel geweigerd ({r.status_code})", limiet=limiet)
        raise ApiFout(f"sleutel geweigerd ({r.status_code})", geldig=False)
    if r.status_code == 429:
        if count:
            await record(db, dienst, ok=False, fout="quotum op (429)", limiet=limiet)
        raise ApiFout("quotum op (429)")
    if r.status_code >= 400:
        if count:
            await record(db, dienst, ok=False, fout=f"antwoord {r.status_code}", limiet=limiet)
        raise ApiFout(f"antwoord {r.status_code}")
    if count:
        await record(db, dienst, ok=True, limiet=limiet)
    if method == "HEAD":
        return r.status_code, limiet
    if as_text:
        return r.status_code, r.text
    try:
        return r.status_code, r.json()
    except ValueError:
        raise ApiFout("onverwacht antwoord (geen JSON)") from None


# --- cache met laatste waarde ----------------------------------------------------------------------------------

def cache_key(name: str) -> str:
    return f"sec:{name}"


async def cached_value(db: AsyncSession, name: str) -> dict:
    st = await db.get(AppState, cache_key(name))
    return dict(st.value or {}) if st else {}


def view(value: dict, ttl: float, now: datetime | None = None) -> dict:
    """Wat de browser ziet: de laatste waarde, wanneer, en of ze verouderd is (fout bij de laatste poging, of te oud)."""
    now = now or now_utc()
    ts = value.get("ts")
    age = (now - datetime.fromisoformat(ts)).total_seconds() if ts else None
    return {"data": value.get("data"), "ts": ts, "fout": value.get("fout"), "fout_ts": value.get("fout_ts"),
            "verouderd": bool(ts) and (bool(value.get("fout")) or (age is not None and age > 2 * ttl))}


ERR_TTL = 600


def due(value: dict, ttl: float, now: datetime | None = None) -> bool:
    """Tijd om opnieuw op te halen: na ttl, of na ERR_TTL als de laatste poging mislukte."""
    now = now or now_utc()
    last = value.get("poging") or value.get("ts")
    wait = min(ttl, ERR_TTL) if value.get("fout") else ttl
    return not last or (now - datetime.fromisoformat(last)).total_seconds() >= wait


async def refresh(db: AsyncSession, name: str, producer: Callable[[], Awaitable[object]],
                  now: datetime | None = None) -> dict:
    """De bron opnieuw ophalen en bewaren. Mislukt het, dan blijft de vorige waarde, met de fout erbij."""
    now = now or now_utc()
    st = await ensure_state(db, cache_key(name))
    value = dict(st.value or {})
    value["poging"] = now.isoformat()
    try:
        value["data"] = await producer()
        value["ts"] = now.isoformat()
        value["fout"] = None
        value["fout_ts"] = None
    except ApiFout as e:
        value["fout"] = str(e)
        value["fout_ts"] = now.isoformat()
    st.value = value
    return value


async def get_cached(db: AsyncSession, name: str, ttl: float, producer: Callable[[], Awaitable[object]],
                     now: datetime | None = None) -> dict:
    """Uit de cache als ze vers genoeg is, anders opnieuw (voor opvragingen vanuit de browser, bv. een IP-adres)."""
    value = await cached_value(db, name)
    if due(value, ttl, now):
        value = await refresh(db, name, producer, now)
    return view(value, ttl, now)


class Gap:
    """Niet vaker dan om de zoveel seconden op Vernieuwen laten drukken (per proces)."""

    def __init__(self, seconds: float):
        self.seconds = seconds
        self.last: dict[str, float] = {}

    def ok(self, key: str) -> bool:
        t = time.monotonic()
        if t - self.last.get(key, -1e9) < self.seconds:
            return False
        self.last[key] = t
        return True


# Rijen voor het kaartje Beveiliging in de widgetrij: elke security-plugin zet hier een functie (db) -> list[dict].
WIDGET_ROWS: dict[str, Callable[[AsyncSession], Awaitable[list[dict]]]] = {}


def ago(ts: str | None, now: datetime | None = None) -> str:
    if not ts:
        return "nog nooit"
    d = (now or now_utc()) - datetime.fromisoformat(ts)
    if d < timedelta(minutes=2):
        return "net"
    if d < timedelta(hours=2):
        return f"{int(d.total_seconds() // 60)} min geleden"
    if d < timedelta(days=2):
        return f"{int(d.total_seconds() // 3600)} u geleden"
    return f"{d.days} dagen geleden"
