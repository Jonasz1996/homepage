"""Het slot van de checks in de database (uitrolbug 13/12, ClusterForge).

Op een cluster van ClusterForge start homepage-ctl.sh de worker pas als hij een advisory lock heeft (een psql-sessie
met SELECT pg_advisory_lock(7316222), application_name cf-homepage-checks-<node>). Stopte die worker, maar bleef de
psql-sessie idle staan, dan hield ze het slot vast: de worker op een andere node wachtte eindeloos, er kwamen geen
checkresultaten meer en /api/healthz gaf op alle nodes 503.

Hier: zien wie het slot heeft en wie wacht (pg_locks), dat melden in /api/healthz en Aandacht, en een slot vrijgeven
dat zeker verweesd is: iemand wacht er al AUTO_AFTER op, de houder is al zo lang idle, en geen enkele worker van het
cluster gaf in die tijd een teken van leven (worker_nodes). Draaide de worker van de houder nog, dan zou hij zijn
heartbeat schrijven; zolang er één worker leeft, blijft het slot dus altijd staan. HOMEPAGE_WORKER_SLOT_VRIJGEVEN=0 zet
het vrijgeven uit (dan alleen melden).
"""

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings

log = logging.getLogger(__name__)

# Na zoveel wachten op het slot: melden (Aandacht, healthz).
WAIT_WARN = timedelta(minutes=2)
# Na zoveel wachten, idle houder en geen worker die leeft: het slot vrijgeven.
AUTO_AFTER = timedelta(minutes=3)
APP_PREFIX = "cf-homepage-checks-"
_last_release = 0.0

QUERY = text("""
SELECT l.pid, l.granted, a.application_name, a.state, a.state_change, a.query_start, a.backend_start
FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.locktype = 'advisory' AND l.classid = :hi AND l.objid = :lo AND l.objsubid = 1
""")


def _aware(t: datetime | None) -> datetime | None:
    return None if t is None else t if t.tzinfo else t.replace(tzinfo=timezone.utc)


async def rows(db: AsyncSession) -> list[dict]:
    """Wie het slot heeft en wie wacht, of [] (geen PostgreSQL, of niemand)."""
    if db.bind.dialect.name != "postgresql":
        return []
    key = get_settings().worker_slot_key
    res = await db.execute(QUERY, {"hi": (key >> 32) & 0xFFFFFFFF, "lo": key & 0xFFFFFFFF})
    return [dict(r._mapping) for r in res]


def _node(app: str | None) -> str | None:
    return app[len(APP_PREFIX):] if app and app.startswith(APP_PREFIX) else None


def analyse(found: list[dict], beats: dict, now: datetime) -> dict | None:
    """None als er niemand wacht; anders wie het slot heeft, hoe lang er gewacht wordt en of het verweesd is."""
    holder = next((r for r in found if r["granted"]), None)
    waiting = [r for r in found if not r["granted"]]
    if not waiting:
        return None
    since = min(_aware(r["query_start"] or r["state_change"] or now) for r in waiting)
    waited = now - since
    out = {"wacht_sinds": since.isoformat(), "wacht_s": int(waited.total_seconds()),
           "wachtend": [_node(r["application_name"]) or r["application_name"] or str(r["pid"]) for r in waiting],
           "houder": None, "houder_pid": None, "houder_idle_s": None, "verweesd": False}
    if holder:
        idle = now - _aware(holder["state_change"] or now) if holder["state"] == "idle" else timedelta(0)
        alive = [h for h, at in (beats or {}).items() if now - _aware(datetime.fromisoformat(at)) < AUTO_AFTER]
        out.update(houder=_node(holder["application_name"]) or holder["application_name"] or str(holder["pid"]),
                   houder_pid=holder["pid"], houder_idle_s=int(idle.total_seconds()),
                   verweesd=waited >= AUTO_AFTER and idle >= AUTO_AFTER and not alive)
    return out


async def status(db: AsyncSession, now: datetime | None = None) -> dict | None:
    from . import nodesleutel
    from .models import AppState

    now = now or datetime.now(timezone.utc)
    try:
        found = await rows(db)
    except Exception:  # geen rechten op pg_stat_activity, ...: dan niets zeggen
        log.debug("slot van de checks: pg_locks niet leesbaar", exc_info=True)
        return None
    if not found:
        return None
    st = await db.get(AppState, nodesleutel.WORKER_KEY)
    return analyse(found, dict(st.value) if st and isinstance(st.value, dict) else {}, now)


async def release_if_orphaned(db: AsyncSession, s: dict | None) -> bool:
    """Een verweesd slot vrijgeven (pg_terminate_backend), hoogstens één keer per minuut per proces."""
    global _last_release
    if not s or not s["verweesd"] or not get_settings().worker_slot_vrijgeven or time.monotonic() - _last_release < 60:
        return False
    _last_release = time.monotonic()
    from .deps import notify

    ok = bool((await db.execute(text("SELECT pg_terminate_backend(:p)"), {"p": s["houder_pid"]})).scalar())
    log.warning("Slot van de checks: verweesde sessie %s (%s) beëindigd: %s", s["houder_pid"], s["houder"], ok)
    if ok:
        notify(db, "Verweesd slot van de checks vrijgegeven",
               f"De databasesessie van {s['houder']} hield het slot van de checks al {s['houder_idle_s'] // 60} min "
               f"vast zonder dat er een worker draaide; {', '.join(map(str, s['wachtend']))} wachtte al "
               f"{s['wacht_s'] // 60} min. De sessie is beëindigd, zodat de worker weer kan starten.",
               level="warn", source="homepage")
        await db.commit()
    return ok
