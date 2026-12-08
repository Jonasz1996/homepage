"""ntfy: één samenvatting per dag van alle meldingen, en meteen een bericht voor de diensten die je kritiek noemt.

De instellingen staan in app_state 'ntfy' (het token versleuteld). Een dienst is kritiek als zijn config
"kritiek": true heeft (ClusterForge laat die sleutel staan). De worker roept run_ntfy elke tick op:

- meteen: nieuwe meldingen (warn, err en het herstel daarvan) over een kritieke dienst, en als je dat wil ook
  beveiligingsmeldingen (aanmeldingen, iets dat stilgelegd werd). Lukt versturen niet, dan opnieuw met wachttijd;
  ouder dan MEETEN_KEEP en het wordt niet meer apart verstuurd (het staat in de samenvatting).
- dagelijks op het ingestelde uur (Brusselse tijd): één bericht met alles sinds de vorige samenvatting, per storing
  samengevat ("NAS down 14:02, hersteld 14:20"), ook wat al meteen verstuurd werd.

Plugin "ntfy" (Jonas, 2026-12-08): ntfy draait nu centraal via ClusterForge (cluster Mailrelay, VIP 192.168.109.10,
topic "homepage"). ClusterForge zet NTFY_URL, NTFY_TOKEN en NTFY_TOPIC in de omgeving; staan die er, dan gaan ze voor
op wat in het venster staat (een leeg NTFY_TOKEN = melden uit zolang je niets zelf instelt). Regels uit de handleiding:
hoogstens 5 seconden wachten op ntfy en nooit een taak laten falen op een melding (mislukt = later opnieuw, de cursor
blijft staan); urgent = dienst plat, high = vandaag bekijken, default = ter info, de rest in de samenvatting; hetzelfde
probleem hoogstens één keer per uur, met een melding als het opgelost is; altijd een Click-link naar het dashboard.

Alles gaat via JSON-publiceren (POST naar de server met topic in de body), zodat titels met é of emoji gewoon werken.
Twee workers tegelijk (een cluster van homepages op één database): een advisory lock zorgt dat er maar één verstuurt.
"""

import logging
import os
import re
import zlib
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import ensure_state
from ..models import AppState, Notification, Service
from ..security import decrypt
from .push import TZ

log = logging.getLogger("homepage.ntfy")

STATE_KEY = "ntfy"
# De centrale ntfy van het homelab (ClusterForge, cluster Mailrelay): het interne VIP-adres, zodat melden blijft werken
# als NPM of Cloudflare plat ligt. De oude server wordt uitgefaseerd.
DEFAULT_URL = "http://192.168.109.10"
DEFAULT_TOPIC = "homepage"
OLD_URL = "http://192.168.105.172:8093"
LEVELS = {"info": 0, "warn": 1, "err": 2}
# min_prio: losse meldingen met een lagere prioriteit wachten op de samenvatting (3 = default, 4 = high, 5 = urgent).
DEFAULT = {"aan": False, "url": DEFAULT_URL, "topic": DEFAULT_TOPIC, "uur": 8, "niveau": "warn", "rustig": False,
           "beveiliging": True, "link": "", "nacht_van": None, "nacht_tot": None, "min_prio": 3}
TOPIC_RE = re.compile(r"^[-_A-Za-z0-9]{1,64}$")
TIMEOUT = 5.0
# Hetzelfde probleem hoogstens één keer per uur.
DEDUP = timedelta(hours=1)
# Een kritieke melding die zo lang niet verstuurd raakte, komt alleen nog in de samenvatting.
MEETEN_KEEP = timedelta(hours=6)
BACKOFF = (30, 120, 600, 1800)
# Zoveel meteen-berichten in één ronde; de rest wordt één bericht "en N meer".
MEETEN_MAX = 5
# Zoveel regels in de samenvatting (ntfy kapt een bericht af rond 4096 bytes).
DIGEST_LINES = 25
MAX_MESSAGE = 3900
LOCK = zlib.crc32(b"homepage:ntfy")

ICON = {"err": "🔴", "warn": "🟠", "info": "🔵", "ok": "🟢"}
TAGS = {"err": ["rotating_light"], "warn": ["warning"], "ok": ["white_check_mark"], "info": ["information_source"]}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hm(dt: datetime) -> str:
    return _aware(dt).astimezone(TZ).strftime("%H:%M")


def _dhm(dt: datetime) -> str:
    return _aware(dt).astimezone(TZ).strftime("%d/%m %H:%M")


def from_env() -> dict | None:
    """NTFY_URL, NTFY_TOKEN en NTFY_TOPIC van ClusterForge. Geen token = niet via de omgeving ingesteld."""
    token = (os.environ.get("NTFY_TOKEN") or "").strip()
    if not token:
        return None
    url = (os.environ.get("NTFY_URL") or "").strip().rstrip("/") or DEFAULT_URL
    topic = (os.environ.get("NTFY_TOPIC") or "").strip() or DEFAULT_TOPIC
    return {"url": url, "topic": topic, "token": token}


def settings(value: dict | None) -> dict:
    cfg = {**DEFAULT, **(value or {})}
    env = from_env()
    cfg["bron"] = "clusterforge" if env else "eigen"
    if env:
        # Via ClusterForge: aan, tenzij je het in het venster uitzette. Het token blijft in de omgeving.
        cfg.update(url=env["url"], topic=env["topic"], _token=env["token"], aan=not (value or {}).get("env_uit"))
    return cfg


def url_ok(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and not parts.username and not parts.query


def is_critical(service: Service) -> bool:
    return bool((service.config or {}).get("kritiek")) or (service.check or {}).get("notify") == "ntfy"


async def critical_ids(db: AsyncSession) -> set[int]:
    """Kritiek in Instellingen → ntfy (config), of "meteen via ntfy" bij de check zelf (ronde 17)."""
    rows = (await db.execute(select(Service.id, Service.config, Service.check))).all()
    return {sid for sid, cfg, check in rows if (isinstance(cfg, dict) and cfg.get("kritiek"))
            or (isinstance(check, dict) and check.get("notify") == "ntfy")}


def _auth(token: str | None) -> dict:
    if not token:
        return {}
    if ":" in token and not token.startswith("tk_"):
        user, _, pw = token.partition(":")
        return {"auth": httpx.BasicAuth(user, pw)}
    return {"headers": {"Authorization": f"Bearer {token}"}}


async def publish(client: httpx.AsyncClient, cfg: dict, title: str, message: str, *, priority: int = 3,
                  tags: list[str] | None = None, click: str | None = None) -> str | None:
    """Eén bericht naar ntfy. Geeft de fout terug, of None als het aankwam."""
    if not cfg.get("topic") or not url_ok(cfg.get("url") or ""):
        return "ntfy is niet ingesteld (server en topic)"
    token = cfg.get("_token")
    if not token and cfg.get("token"):
        try:
            token = decrypt(cfg["token"])
        except Exception:  # noqa: BLE001 - sleutel gewisseld
            return "Het token kan niet meer gelezen worden: vul het opnieuw in"
    body = {"topic": cfg["topic"], "title": title[:250], "message": message[:MAX_MESSAGE] or title[:250],
            "priority": priority, "tags": tags or []}
    if click:
        body["click"] = click
    try:
        r = await client.post(cfg["url"].rstrip("/"), json=body, timeout=TIMEOUT, **_auth(token))
    except httpx.HTTPError as e:
        return f"{type(e).__name__}: {e}"[:300] or type(e).__name__
    if r.status_code in (401, 403):
        return f"HTTP {r.status_code}: de server weigert (token of rechten op het topic)"
    if r.status_code >= 300:
        return f"HTTP {r.status_code}: {r.text[:200]}"
    return None


def _click(cfg: dict, n_id: int | None = None) -> str | None:
    # Zelf ingevuld, anders het adres waarop je het dashboard laatst opende (bij Bewaren of Testmelding).
    base = (cfg.get("link") or cfg.get("link_auto") or "").rstrip("/")
    if not base or not url_ok(base):
        return None
    return f"{base}/?open=melding&n={n_id}" if n_id else f"{base}/?open=notifications"


# --- meteen ------------------------------------------------------------------------------------------------

def in_night(cfg: dict, now: datetime) -> bool:
    """Ronde 26 nr. 1: nachtrust van nacht_van tot nacht_tot uur (Brusselse tijd), ook over middernacht (23 tot 7)."""
    van, tot = cfg.get("nacht_van"), cfg.get("nacht_tot")
    if not isinstance(van, int) or not isinstance(tot, int) or van == tot:
        return False
    h = now.astimezone(TZ).hour
    return van <= h < tot if van < tot else (h >= van or h < tot)


def wants_now(n, critical: set[int], cfg: dict, now: datetime | None = None) -> bool:
    if n.source == "rapport":
        return False
    # Ronde 26 nr. 1: 's nachts alleen wat rood is (en het herstel daarvan) meteen; oranje wacht op de samenvatting.
    if now is not None and in_night(cfg, now) and (n.recovers if n.level == "ok" else n.level) != "err":
        return False
    # Beveiliging: aanmeldingen en stilleggen (auth), en de security-plugins (nieuwe poort of CVE op het WAN, ...).
    if n.source in ("auth", "beveiliging") and cfg.get("beveiliging") and n.level in ("warn", "err"):
        return True
    if n.service_id is None or n.service_id not in critical:
        return False
    if n.level in ("warn", "err"):
        return True
    # Herstel van een storing (niet "back-up gelukt" of zo).
    return n.level == "ok" and bool(n.recovers or n.push_key)


def _prio(n) -> int:
    """urgent (5) = storing, high (4) = waarschuwing, default (3) = opgelost of ter info."""
    return {"err": 5, "warn": 4}.get(n.level, 3)


def _title(title: str) -> str:
    return title if title.lower().startswith("homepage") else f"Homepage: {title}"


def _wanted(n, cfg: dict, sent: dict, now: datetime) -> bool:
    """Minimale prioriteit en ontdubbelen. sent[sleutel] = {lvl: zwaarste verstuurde probleem, p: wanneer, last: wat
    het laatst verstuurd werd}. Een herstel komt als het probleem verstuurd werd (ook onder de minimale prioriteit)."""
    key = n.push_key
    rec = sent.get(key) if key else None
    if n.level == "ok":
        if rec is not None:
            return rec["last"] != "ok"
        return _prio(n) >= int(cfg.get("min_prio") or 3)
    if _prio(n) < int(cfg.get("min_prio") or 3):
        return False
    # Binnen het uur alleen nog als het erger werd (oranje → rood).
    return rec is None or now - datetime.fromisoformat(rec["p"]) >= DEDUP \
        or LEVELS.get(n.level, 0) > LEVELS.get(rec["lvl"], 0)


def _remember(n, sent: dict, now: datetime) -> None:
    if not n.push_key:
        return
    rec = sent.get(n.push_key)
    if n.level == "ok":
        if rec is not None:
            rec["last"] = "ok"
        return
    sent[n.push_key] = {"lvl": n.level, "p": now.isoformat(), "last": n.level}


async def _send_now(db: AsyncSession, client: httpx.AsyncClient, cfg: dict, st: AppState,
                    now: datetime) -> None:
    value = st.value
    retry_at = value.get("meteen_opnieuw")
    if retry_at and datetime.fromisoformat(retry_at) > now:
        return
    cursor = int(value.get("cursor_meteen") or 0)
    rows = list((await db.execute(select(Notification).where(Notification.id > cursor)
                                  .order_by(Notification.id).limit(200))).scalars())
    if not rows:
        return
    critical = await critical_ids(db)
    picked = [n for n in rows if wants_now(n, critical, cfg, now) and now - _aware(n.ts) < MEETEN_KEEP]
    # Per storing alleen het nieuwste ("down" en "weer bereikbaar" in dezelfde ronde: alleen het herstel).
    newest: "OrderedDict[str, Notification]" = OrderedDict()
    for n in picked:
        newest.pop(n.push_key or f"n{n.id}", None)
        newest[n.push_key or f"n{n.id}"] = n
    sent = {k: v for k, v in (value.get("verstuurd") or {}).items()
            if now - datetime.fromisoformat(v["p"]) < timedelta(hours=24)}
    todo = [n for n in newest.values() if _wanted(n, cfg, sent, now)]
    rest: list = []
    if len(todo) > MEETEN_MAX:
        rest, todo = todo[:len(todo) - (MEETEN_MAX - 1)], todo[len(todo) - (MEETEN_MAX - 1):]
    error = None
    for n in todo:
        error = await publish(client, cfg, _title(n.title), n.body or "", priority=_prio(n),
                              tags=[*TAGS.get(n.level, []), "homepage"], click=_click(cfg, n.id))
        if error:
            break
        _remember(n, sent, now)
    if not error and rest:
        worst = max((n.level for n in rest), key=lambda lv: LEVELS.get(lv, -1))
        lines = "\n".join(f"{ICON.get(n.level, '•')} {n.title}" for n in rest[-10:])
        error = await publish(client, cfg, f"Homepage: {len(rest)} kritieke meldingen meer", lines,
                              priority={"err": 5, "warn": 4}.get(worst, 3), tags=[*TAGS.get(worst, []), "homepage"],
                              click=_click(cfg))
        if not error:
            for n in rest:
                _remember(n, sent, now)
    if error:
        attempts = int(value.get("meteen_pogingen") or 0) + 1
        wait = BACKOFF[min(attempts, len(BACKOFF)) - 1]
        st.value = {**value, "verstuurd": sent, "meteen_pogingen": attempts, "laatste_fout": error,
                    "laatste_fout_op": now.isoformat(),
                    "meteen_opnieuw": (now + timedelta(seconds=wait)).isoformat()}
        return
    st.value = {**value, "verstuurd": sent, "cursor_meteen": rows[-1].id, "meteen_pogingen": 0, "meteen_opnieuw": None,
                **({"laatst_ok": now.isoformat(), "laatste_fout": None} if todo else {})}


# --- dagelijks ---------------------------------------------------------------------------------------------

def _include(level: str, recovers: str | None, niveau: str) -> bool:
    if level == "ok":
        level = recovers or "info"
    return LEVELS.get(level, 0) >= LEVELS.get(niveau, 1)


def digest(rows: list, niveau: str, since: datetime | None, critical: set[int] | None = None) -> tuple[str, str, int, list]:
    """(titel, tekst, prioriteit, tags) van de samenvatting over deze meldingen (oudste eerst)."""
    critical = critical or set()
    groups: "OrderedDict[str, dict]" = OrderedDict()
    for n in rows:
        if n.source == "rapport":
            continue
        key = n.push_key or f"n{n.id}"
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"first": n, "last": n, "count": 0, "worst": None, "recovers": None}
        g["last"] = n
        if n.level == "ok":
            g["recovers"] = max((g["recovers"], n.recovers), key=lambda lv: LEVELS.get(lv or "", -1))
        else:
            g["count"] += 1
            if g["count"] == 1:
                g["first"] = n
            if g["worst"] is None or LEVELS.get(n.level, 0) > LEVELS.get(g["worst"], 0):
                g["worst"] = n.level
    items = []
    for g in groups.values():
        worst = g["worst"]
        if worst is None:
            if not _include("ok", g["recovers"], niveau):
                continue
        elif not _include(worst, None, niveau):
            continue
        items.append(g)
    open_err = [g for g in items if g["worst"] and g["last"].level != "ok" and g["worst"] == "err"]
    open_warn = [g for g in items if g["worst"] and g["last"].level != "ok" and g["worst"] != "err"]
    solved = [g for g in items if g["worst"] and g["last"].level == "ok"]
    only_ok = [g for g in items if not g["worst"]]
    when = f"sinds {_dhm(since)}" if since else "de voorbije dag"
    if not items:
        return ("Homepage: rustige dag", f"Geen meldingen {when}. Alles draait.", 1, ["sunny"])
    parts = []
    if open_err:
        parts.append(f"{len(open_err)} storing{'en' if len(open_err) > 1 else ''} nog open")
    if open_warn:
        parts.append(f"{len(open_warn)} waarschuwing{'en' if len(open_warn) > 1 else ''} nog open")
    if solved:
        parts.append(f"{len(solved)} opgelost")
    if only_ok:
        parts.append(f"{len(only_ok)} keer hersteld")
    lines = [f"{', '.join(parts).capitalize()} ({when})."]

    def line(g: dict) -> str:
        first, last = g["first"], g["last"]
        star = "★ " if first.service_id in critical else ""
        icon = ICON.get(g["worst"] or "ok", "•")
        more = f", {g['count']}×" if g["count"] > 1 else ""
        if g["worst"] and last.level == "ok":
            return f"{icon} {star}{first.title} ({_hm(first.ts)}{more}), hersteld {_hm(last.ts)}"
        if g["worst"]:
            return f"{icon} {star}{first.title} ({_hm(first.ts)}{more})"
        return f"{icon} {star}{last.title} ({_hm(last.ts)})"

    ordered = open_err + open_warn + solved + only_ok
    for g in ordered[:DIGEST_LINES]:
        lines.append(line(g))
    if len(ordered) > DIGEST_LINES:
        lines.append(f"… en {len(ordered) - DIGEST_LINES} meer in het meldingencentrum.")
    if open_err:
        prio, tags = 4, ["rotating_light"]
    elif open_warn:
        prio, tags = 3, ["warning"]
    else:
        prio, tags = 2, ["white_check_mark"]
    return ("Homepage: dagoverzicht", "\n".join(lines), prio, tags)


def digest_due(cfg: dict, now: datetime) -> bool:
    local = now.astimezone(TZ)
    return local.hour >= int(cfg.get("uur", 8)) and cfg.get("laatste_dag") != local.date().isoformat()


async def build_digest(db: AsyncSession, cfg: dict, after_id: int, upto_id: int | None = None,
                       since: datetime | None = None) -> tuple[str, str, int, list]:
    q = select(Notification).where(Notification.id > after_id)
    if upto_id is not None:
        q = q.where(Notification.id <= upto_id)
    rows = list((await db.execute(q.order_by(Notification.id).limit(5000))).scalars())
    return digest(rows, cfg.get("niveau", "warn"), since, await critical_ids(db))


async def _send_digest(db: AsyncSession, client: httpx.AsyncClient, cfg: dict, st: AppState,
                       now: datetime) -> None:
    value = st.value
    retry_at = value.get("dag_opnieuw")
    if retry_at and datetime.fromisoformat(retry_at) > now:
        return
    top = (await db.execute(select(func.coalesce(func.max(Notification.id), 0)))).scalar_one()
    since = datetime.fromisoformat(value["dag_sinds"]) if value.get("dag_sinds") else None
    title, message, prio, tags = await build_digest(db, cfg, int(value.get("cursor_dag") or 0), top, since)
    today = now.astimezone(TZ).date().isoformat()
    done = {"laatste_dag": today, "cursor_dag": top, "dag_sinds": now.isoformat(), "dag_pogingen": 0,
            "dag_opnieuw": None}
    if prio == 1 and not cfg.get("rustig"):
        st.value = {**value, **done}
        return
    error = await publish(client, cfg, title, message, priority=prio, tags=tags, click=_click(cfg))
    if error:
        attempts = int(value.get("dag_pogingen") or 0) + 1
        wait = BACKOFF[min(attempts, len(BACKOFF)) - 1]
        st.value = {**value, "dag_pogingen": attempts, "laatste_fout": error, "laatste_fout_op": now.isoformat(),
                    "dag_opnieuw": (now + timedelta(seconds=wait)).isoformat()}
        return
    st.value = {**value, **done, "laatst_ok": now.isoformat(), "laatste_dag_ok": now.isoformat(),
                "laatste_fout": None}


# --- de worker ---------------------------------------------------------------------------------------------

async def start_cursors(db: AsyncSession, value: dict, now: datetime) -> dict:
    """Bij het aanzetten: niets van vroeger opnieuw versturen. De eerste samenvatting komt op het volgende uur."""
    top = (await db.execute(select(func.coalesce(func.max(Notification.id), 0)))).scalar_one()
    out = {**value, "cursor_meteen": top, "cursor_dag": top, "dag_sinds": now.isoformat(),
           "meteen_opnieuw": None, "dag_opnieuw": None, "meteen_pogingen": 0, "dag_pogingen": 0}
    local = now.astimezone(TZ)
    if local.hour >= int(out.get("uur", 8)):
        out["laatste_dag"] = local.date().isoformat()
    return out


async def run_ntfy(db: AsyncSession, client: httpx.AsyncClient, now: datetime | None = None) -> None:
    """Meteen-berichten en, als het tijd is, de samenvatting. Commit zelf."""
    from .. import plugins

    st = await db.get(AppState, STATE_KEY)
    if not settings(st.value if st else None).get("aan") or not await plugins.enabled(db, "ntfy"):
        return
    if st is None:
        st = await state(db)
    if db.bind.dialect.name == "postgresql":
        got = (await db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK})).scalar()
        if not got:
            return
        st = await db.get(AppState, STATE_KEY, populate_existing=True)
        if st is None or not settings(st.value).get("aan"):
            await db.commit()
            return
    now = now or datetime.now(timezone.utc)
    cfg = settings(st.value)
    if "cursor_meteen" not in st.value:
        st.value = await start_cursors(db, st.value, now)
        cfg = settings(st.value)
    await _send_now(db, client, cfg, st, now)
    cfg = settings(st.value)
    if digest_due(cfg, now):
        await _send_digest(db, client, cfg, st, now)
    await db.commit()


async def state(db: AsyncSession) -> AppState:
    return await ensure_state(db, STATE_KEY, dict(DEFAULT))
