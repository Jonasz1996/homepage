"""ntfy: alleen de eigen, functionele meldingen van de homepage, als problemen met een vaste ID.

Centraal meldingsysteem (plan goedgekeurd door Jonas, 2026-12-08), transport ntfy op het Mailrelay-cluster (VIP
192.168.40.11), één topic per applicatie (hier "homepage"):

1. Niets overlappend. ClusterForge meldt ALLE infra: een dienst up/down, schijf, back-ups, certificaten van diensten,
   updates, DB-replica's. De homepage stuurt daarom niets meer over tegels die plat liggen of traag zijn (ook niet
   voor "kritieke" diensten), en niets over haar eigen gezondheid (schijf, PostgreSQL, worker): dat ziet ClusterForge.
   Wat wel komt, zijn de dingen die alleen de homepage weet: zie FUNCTIONEEL (nieuwe open poort of CVE op het WAN, IP
   op een dreigingslijst, certificaat van een onbekende uitgever, API-sleutel geweigerd of quotum bijna op, een
   API-token dat verloopt, en als je dat wil aanmeldingen en iets dat stilgelegd werd).
2. Problemen in plaats van een berichtenstroom. Elke melding heeft een vaste probleem-ID (de push_key van de melding,
   of bron + titel). Die gaat als sequence_id mee naar ntfy (zodat de app hetzelfde bericht bijwerkt) en staat
   onderaan het bericht. "Opgelost: ..." met dezelfde ID sluit het probleem. Herhalingen van een open probleem worden
   gebundeld: niets nieuws zolang het open is, tenzij het erger wordt; na HERINNER nog één keer "nog open, N×".
3. Vaste prioriteitentabel voor alle apps: 5 dienst plat/dataverlies, 4 degraded/back-up mislukt, 3 waarschuwing,
   2 info, 1 gelukt/ruis. De homepage gebruikt geen 5 (een plat liggende dienst is van ClusterForge): rood = 4,
   oranje = 3, info en "Opgelost" = 2, de rustige dag = 1.

Het dagoverzicht (vroeger: alle meldingen van de dag) staat standaard uit: open problemen staan al in ntfy tot hun
"Opgelost" komt. Wie het toch wil, krijgt alleen de functionele problemen van de voorbije dag (prioriteit 2).

ClusterForge zet NTFY_URL, NTFY_TOKEN en NTFY_TOPIC in de omgeving; staan die er, dan gaan ze voor op wat in het venster
staat. Het token komt nooit in de database, een log of een melding. Hoogstens 5 seconden wachten op ntfy en nooit een
taak laten falen op een melding (mislukt = later opnieuw, de cursor blijft staan). Altijd een Click-link naar het
dashboard. Twee workers tegelijk (een cluster van homepages op één database): een advisory lock zorgt dat er maar één
verstuurt.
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

from ..i18n import tr
from ..db import ensure_state
from ..models import AppState, Notification, Service
from ..security import decrypt
from .push import TZ

log = logging.getLogger("homepage.ntfy")

STATE_KEY = "ntfy"
# Geen vaste server in de code: in het venster, of NTFY_URL in de omgeving (ClusterForge zet die: het interne VIP-adres
# van de centrale ntfy, zodat melden blijft werken als NPM of Cloudflare plat ligt). Zonder server gaat er niets weg.
DEFAULT_URL = ""
DEFAULT_TOPIC = "homepage"
OLD_URL = ""
LEVELS = {"info": 0, "warn": 1, "err": 2}
# min_prio: lagere prioriteiten gaan niet naar ntfy (ze blijven in het meldingencentrum). 2 = ook info, 3 = vanaf
# waarschuwing (standaard), 4 = alleen rood.
DEFAULT = {"aan": False, "url": DEFAULT_URL, "topic": DEFAULT_TOPIC, "uur": 8, "niveau": "warn", "rustig": False,
           "beveiliging": True, "link": "", "nacht_van": None, "nacht_tot": None, "min_prio": 3,
           "dagoverzicht": False}
TOPIC_RE = re.compile(r"^[-_A-Za-z0-9]{1,64}$")
TIMEOUT = 5.0

# Wat de homepage zelf meldt (bron van de melding). De rest (monitor, back-up, hardware, homepage, cluster, ...) is
# infra en komt van ClusterForge. "auth" alleen met de vink beveiliging (aanmeldingen, iets dat stilgelegd werd).
FUNCTIONEEL = {
    "beveiliging": "security-plugins (WAN, CVE-radar, dreigingsfeeds, certificaten, API-sleutels)",
    "blootstelling": "een naam die van buitenaf open staat",
    "tokens": "een API-token dat verloopt of verlopen is",
    "auth": "aanmeldingen en iets dat stilgelegd werd",
}
# Prioriteitentabel (centraal plan): rood 4, oranje 3, info en opgelost 2, ruis 1. Nooit 5: dat is ClusterForge.
PRIO = {"err": 4, "warn": 3, "info": 2, "ok": 2}
# Een open probleem dat blijft terugkomen: na zo lang nog één herinnering met het aantal keer.
HERINNER = timedelta(hours=24)
# Zo lang onthouden we een open probleem (om het "Opgelost" te kunnen sturen); opgeloste 2 dagen.
ONTHOUD_OPEN = timedelta(days=30)
ONTHOUD_OPGELOST = timedelta(days=2)
# Een melding die zo lang niet verstuurd raakte (ntfy plat), komt niet meer apart (een "Opgelost" wel).
MEETEN_KEEP = timedelta(hours=12)
BACKOFF = (30, 120, 600, 1800)
# Zoveel berichten in één ronde; de rest wordt één bericht "en N meer".
MEETEN_MAX = 5
# Zoveel regels in het dagoverzicht (ntfy kapt een bericht af rond 4096 bytes).
DIGEST_LINES = 25
MAX_MESSAGE = 3900
LOCK = zlib.crc32(b"homepage:ntfy")
SEQ_RE = re.compile(r"[^-_A-Za-z0-9]")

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
    # Van vóór de prioriteitentabel: 5 bestaat niet meer voor de homepage.
    cfg["min_prio"] = min(max(int(cfg.get("min_prio") or 3), 2), 4)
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
    """Kritiek (config of "meteen via ntfy" bij de check). Sinds het centrale plan stuurt ntfy hier niets meer voor:
    up/down komt van ClusterForge. De markering blijft bestaan (ClusterForge-beheer, import uit Kuma)."""
    return bool((service.config or {}).get("kritiek")) or (service.check or {}).get("notify") == "ntfy"


async def critical_ids(db: AsyncSession) -> set[int]:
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


def sequence_id(problem: str) -> str:
    """De probleem-ID als ntfy-sequence_id: letters, cijfers, - en _, hoogstens 64 tekens (anders met een hash)."""
    s = SEQ_RE.sub("-", f"homepage-{problem}")
    return s if len(s) <= 64 else f"{s[:55]}-{zlib.crc32(problem.encode()):08x}"


async def publish(client: httpx.AsyncClient, cfg: dict, title: str, message: str, *, priority: int = 3,
                  tags: list[str] | None = None, click: str | None = None, seq: str | None = None) -> str | None:
    """Eén bericht naar ntfy. Geeft de fout terug, of None als het aankwam. De fout bevat nooit het token."""
    if not cfg.get("topic") or not url_ok(cfg.get("url") or ""):
        return "ntfy is niet ingesteld (server en topic)"
    token = cfg.get("_token")
    if not token and cfg.get("token"):
        try:
            token = decrypt(cfg["token"])
        except Exception:  # noqa: BLE001 - sleutel gewisseld
            return "Het token kan niet meer gelezen worden: vul het opnieuw in"
    if not (cfg.get("url") or "").strip():
        return "Geen ntfy-server ingesteld"
    # In de standaardtaal van de installatie (de tekst in de code is Nederlands, app/i18n.py).
    title, message = tr(title), tr(message)
    body = {"topic": cfg["topic"], "title": title[:250], "message": message[:MAX_MESSAGE] or title[:250],
            "priority": priority, "tags": tags or []}
    if click:
        body["click"] = click
    if seq:
        body["sequence_id"] = seq
    try:
        r = await client.post(cfg["url"].rstrip("/"), json=body, timeout=TIMEOUT, **_auth(token))
        if seq and r.status_code == 400 and "sequence" in r.text.lower():
            # Een oudere ntfy die sequence_id niet kent: dan zonder (de ID staat ook in de tekst).
            body.pop("sequence_id")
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


# --- welke meldingen, welke prioriteit ----------------------------------------------------------------------

def in_night(cfg: dict, now: datetime) -> bool:
    """Ronde 26 nr. 1: nachtrust van nacht_van tot nacht_tot uur (Brusselse tijd), ook over middernacht (23 tot 7)."""
    van, tot = cfg.get("nacht_van"), cfg.get("nacht_tot")
    if not isinstance(van, int) or not isinstance(tot, int) or van == tot:
        return False
    h = now.astimezone(TZ).hour
    return van <= h < tot if van < tot else (h >= van or h < tot)


def functional(n, cfg: dict) -> bool:
    """Een eigen, functionele melding van de homepage (geen infra: die komt van ClusterForge)."""
    if n.source not in FUNCTIONEEL:
        return False
    return n.source != "auth" or bool(cfg.get("beveiliging"))


def problem_id(n) -> str:
    """Vaste probleem-ID: de sleutel van de melding, anders bron + titel (zodat dezelfde melding gebundeld wordt)."""
    if n.push_key:
        return n.push_key
    return f"{n.source}:{zlib.crc32((n.title or '').encode()):08x}"


def _prio(n) -> int:
    return PRIO.get(n.level, 2)


def _title(title: str) -> str:
    return title if title.lower().startswith("homepage") else f"Homepage: {title}"


def _footer(pid: str, extra: str = "") -> str:
    return f"{extra}\n\nProbleem-ID: {pid}".lstrip("\n")


def _prune(sent: dict, now: datetime) -> dict:
    out = {}
    for k, v in sent.items():
        try:
            when = datetime.fromisoformat(v.get("t") or v["p"])
        except (KeyError, ValueError):
            continue
        keep = ONTHOUD_OPGELOST if v.get("last") == "ok" else ONTHOUD_OPEN
        if now - when < keep:
            out[k] = v
    return out


def plan(n, cfg: dict, sent: dict, now: datetime) -> tuple[str, int, str] | None:
    """Wat er voor deze melding naar ntfy moet: (titel, prioriteit, extra tekst), of None (niets of gebundeld).
    sent[probleem-ID] = {lvl: zwaarste niveau, p: eerst verstuurd, t: laatst verstuurd, last: laatste toestand,
    n: aantal keer gezien sinds het verstuurd werd}."""
    pid = problem_id(n)
    rec = sent.get(pid)
    if n.level == "ok":
        # Opgelost alleen voor een probleem dat via ntfy gemeld werd (en nog open is).
        if rec is None or rec.get("last") == "ok":
            return None
        return (f"Opgelost: {n.title}", PRIO["ok"], "")
    if _prio(n) < int(cfg.get("min_prio") or 3):
        return None
    if rec is None or rec.get("last") == "ok":
        return (n.title, _prio(n), "")
    # Open probleem dat terugkomt: bundelen. Erger wel meteen; na HERINNER één herinnering met het aantal.
    if LEVELS.get(n.level, 0) > LEVELS.get(rec.get("lvl"), 0):
        return (n.title, _prio(n), "")
    last = datetime.fromisoformat(rec.get("t") or rec["p"])
    if now - last >= HERINNER:
        count = int(rec.get("n") or 1) + 1
        return (f"{n.title} (nog open)", _prio(n),
                f"{count}× gezien sinds {_dhm(datetime.fromisoformat(rec['p']))}.")
    return None


def _remember(n, sent: dict, now: datetime, published: bool) -> None:
    pid = problem_id(n)
    rec = sent.get(pid)
    if n.level == "ok":
        if rec is not None and published:
            rec.update(last="ok", t=now.isoformat())
        return
    if not published:
        if rec is not None and rec.get("last") != "ok":
            rec["n"] = int(rec.get("n") or 1) + 1
        return
    if rec is None or rec.get("last") == "ok":
        sent[pid] = {"lvl": n.level, "p": now.isoformat(), "t": now.isoformat(), "last": n.level, "n": 1}
    else:
        worst = max(rec.get("lvl") or "info", n.level, key=lambda lv: LEVELS.get(lv, 0))
        rec.update(lvl=worst, last=n.level, t=now.isoformat(), n=int(rec.get("n") or 1) + 1)


async def _send_now(db: AsyncSession, client: httpx.AsyncClient, cfg: dict, st: AppState,
                    now: datetime) -> None:
    value = st.value
    retry_at = value.get("meteen_opnieuw")
    if retry_at and datetime.fromisoformat(retry_at) > now:
        return
    cursor = int(value.get("cursor_meteen") or 0)
    rows = list((await db.execute(select(Notification).where(Notification.id > cursor)
                                  .order_by(Notification.id).limit(200))).scalars())
    # Uitgesteld tijdens de nachtrust: nu alsnog (als het niet meer nacht is).
    night = in_night(cfg, now)
    waiting = [int(i) for i in value.get("wacht") or []]
    if waiting and not night:
        rows = list((await db.execute(select(Notification).where(Notification.id.in_(waiting))
                                      .order_by(Notification.id))).scalars()) + rows
        waiting = []
    if not rows and value.get("wacht") == waiting:
        return
    sent = _prune(value.get("verstuurd") or {}, now)
    picked = [n for n in rows if functional(n, cfg) and (n.level == "ok" or now - _aware(n.ts) < MEETEN_KEEP)]
    todo: list[tuple] = []
    for n in picked:
        p = plan(n, cfg, sent, now)
        if p is None:
            if n.level == "ok":
                # Gekomen en weer weg in dezelfde ronde, nog niet verstuurd: niets te melden.
                todo = [t for t in todo if problem_id(t[0]) != problem_id(n)]
            _remember(n, sent, now, published=False)
            continue
        if night and p[1] < 4 and n.level != "ok":
            # Nachtrust: alleen rood (4) meteen, de rest na de nacht.
            waiting.append(n.id)
            continue
        # Per probleem alleen het nieuwste uit deze ronde ("nieuw" en "opgelost" samen: alleen het opgeloste).
        todo = [t for t in todo if problem_id(t[0]) != problem_id(n)]
        todo.append((n, p))
    rest: list = []
    if len(todo) > MEETEN_MAX:
        rest, todo = todo[:len(todo) - (MEETEN_MAX - 1)], todo[len(todo) - (MEETEN_MAX - 1):]
    error = None
    for n, (title, prio, extra) in todo:
        pid = problem_id(n)
        body = "\n".join(x for x in (n.body or "", extra) if x)
        error = await publish(client, cfg, _title(title), _footer(pid, body), priority=prio,
                              tags=[*TAGS.get(n.level, []), "homepage"], click=_click(cfg, n.id),
                              seq=sequence_id(pid))
        if error:
            break
        _remember(n, sent, now, published=True)
    if not error and rest:
        worst = max((n.level for n, _ in rest), key=lambda lv: LEVELS.get(lv, -1))
        lines = "\n".join(f"{ICON.get(n.level, '•')} {t} ({problem_id(n)})" for n, (t, _, _) in rest[-10:])
        error = await publish(client, cfg, f"Homepage: {len(rest)} meldingen meer", lines,
                              priority=PRIO.get(worst, 2), tags=[*TAGS.get(worst, []), "homepage"],
                              click=_click(cfg))
        if not error:
            for n, _ in rest:
                _remember(n, sent, now, published=True)
    if error:
        attempts = int(value.get("meteen_pogingen") or 0) + 1
        wait = BACKOFF[min(attempts, len(BACKOFF)) - 1]
        st.value = {**value, "meteen_pogingen": attempts, "laatste_fout": error,
                    "laatste_fout_op": now.isoformat(),
                    "meteen_opnieuw": (now + timedelta(seconds=wait)).isoformat()}
        return
    top = max([cursor] + [n.id for n in rows if n.id > cursor])
    st.value = {**value, "verstuurd": sent, "cursor_meteen": top, "meteen_pogingen": 0, "meteen_opnieuw": None,
                "wacht": sorted(set(waiting))[-200:],
                **({"laatst_ok": now.isoformat(), "laatste_fout": None} if todo or rest else {})}


def open_problems(value: dict) -> list[dict]:
    """De problemen die via ntfy gemeld werden en nog geen "Opgelost" kregen (voor het venster)."""
    out = [{"id": k, "niveau": v.get("lvl"), "sinds": v.get("p"), "keer": int(v.get("n") or 1)}
           for k, v in (value.get("verstuurd") or {}).items() if v.get("last") != "ok"]
    return sorted(out, key=lambda x: x["sinds"] or "", reverse=True)


# --- dagoverzicht (optioneel) -------------------------------------------------------------------------------

def _include(level: str, recovers: str | None, niveau: str) -> bool:
    if level == "ok":
        level = recovers or "info"
    return LEVELS.get(level, 0) >= LEVELS.get(niveau, 1)


def digest(rows: list, niveau: str, since: datetime | None, cfg: dict | None = None) -> tuple[str, str, int, list]:
    """(titel, tekst, prioriteit, tags) van het dagoverzicht over deze meldingen (oudste eerst): alleen de eigen,
    functionele problemen, per probleem-ID samengevat."""
    cfg = cfg if cfg is not None else DEFAULT
    groups: "OrderedDict[str, dict]" = OrderedDict()
    for n in rows:
        if not functional(n, cfg):
            continue
        key = problem_id(n)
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
        return ("Homepage: rustige dag", f"Geen eigen meldingen {when}.", 1, ["sunny"])
    parts = []
    if open_err:
        parts.append(f"{len(open_err)} probleem{'en' if len(open_err) > 1 else ''} nog open")
    if open_warn:
        parts.append(f"{len(open_warn)} waarschuwing{'en' if len(open_warn) > 1 else ''} nog open")
    if solved:
        parts.append(f"{len(solved)} opgelost")
    if only_ok:
        parts.append(f"{len(only_ok)} keer opgelost")
    lines = [f"{', '.join(parts).capitalize()} ({when})."]

    def line(g: dict) -> str:
        first, last = g["first"], g["last"]
        icon = ICON.get(g["worst"] or "ok", "•")
        more = f", {g['count']}×" if g["count"] > 1 else ""
        if g["worst"] and last.level == "ok":
            return f"{icon} {first.title} ({_hm(first.ts)}{more}), opgelost {_hm(last.ts)}"
        if g["worst"]:
            return f"{icon} {first.title} ({_hm(first.ts)}{more})"
        return f"{icon} {last.title} ({_hm(last.ts)})"

    ordered = open_err + open_warn + solved + only_ok
    for g in ordered[:DIGEST_LINES]:
        lines.append(line(g))
    if len(ordered) > DIGEST_LINES:
        lines.append(f"… en {len(ordered) - DIGEST_LINES} meer in het meldingencentrum.")
    tags = ["rotating_light"] if open_err else ["warning"] if open_warn else ["white_check_mark"]
    # Een overzicht is info (2): wat dringend is, kwam al meteen.
    return ("Homepage: dagoverzicht", "\n".join(lines), 2, tags)


def digest_due(cfg: dict, now: datetime) -> bool:
    if not cfg.get("dagoverzicht"):
        return False
    local = now.astimezone(TZ)
    return local.hour >= int(cfg.get("uur", 8)) and cfg.get("laatste_dag") != local.date().isoformat()


async def build_digest(db: AsyncSession, cfg: dict, after_id: int, upto_id: int | None = None,
                       since: datetime | None = None) -> tuple[str, str, int, list]:
    q = select(Notification).where(Notification.id > after_id, Notification.source.in_(list(FUNCTIONEEL)))
    if upto_id is not None:
        q = q.where(Notification.id <= upto_id)
    rows = list((await db.execute(q.order_by(Notification.id).limit(5000))).scalars())
    return digest(rows, cfg.get("niveau", "warn"), since, cfg)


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
    error = await publish(client, cfg, title, message, priority=prio, tags=tags, click=_click(cfg),
                          seq="homepage-dagoverzicht")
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
    """Bij het aanzetten: niets van vroeger opnieuw versturen. Het eerste dagoverzicht komt op het volgende uur."""
    top = (await db.execute(select(func.coalesce(func.max(Notification.id), 0)))).scalar_one()
    out = {**value, "cursor_meteen": top, "cursor_dag": top, "dag_sinds": now.isoformat(),
           "meteen_opnieuw": None, "dag_opnieuw": None, "meteen_pogingen": 0, "dag_pogingen": 0}
    local = now.astimezone(TZ)
    if local.hour >= int(out.get("uur", 8)):
        out["laatste_dag"] = local.date().isoformat()
    return out


async def run_ntfy(db: AsyncSession, client: httpx.AsyncClient, now: datetime | None = None) -> None:
    """De eigen problemen meteen en, als je het aanzette en het tijd is, het dagoverzicht. Commit zelf."""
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
