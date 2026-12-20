"""Crashlog (Beheer → Crashlog): elke fout met een traceback uit de API, de worker en de syslog-ontvanger, op één plek.

Elk proces vangt die fouten in zijn logring (logring.RingHandler: log.exception, een 500 van uvicorn) en zet ze hier
in AppState "crashlog", gemaskeerd met de patronen uit masking.py. De worker doet dat bij zijn hartslag, de
syslog-ontvanger elke minuut, de API elke minuut en bij elk openen van het venster. Bij het exporteren gaan ook de
geheimen die het dashboard zelf kent eruit (diagnose.known_secrets), zoals bij de diagnose.

Niets verlaat het dashboard vanzelf: een bug melden gaat met een link naar GitHub die je zelf opent, met alleen
versie, installatie en de soort fout; de export voeg je er zelf aan toe."""

import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import logring
from .db import ensure_state
from .models import AppState

KEY = "crashlog"
SETTINGS_KEY = "crashlog_instellingen"
DEFAULT_KEEP = 200
MIN_KEEP, MAX_KEEP = 20, 1000


async def settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, SETTINGS_KEY)
    v = dict(st.value) if st and isinstance(st.value, dict) else {}
    try:
        keep = min(max(int(v.get("bewaren") or DEFAULT_KEEP), MIN_KEEP), MAX_KEEP)
    except (TypeError, ValueError):
        keep = DEFAULT_KEEP
    return {"aan": v.get("aan", True) is not False, "bewaren": keep}


async def save_settings(db: AsyncSession, aan: bool, bewaren: int) -> dict:
    st = await ensure_state(db, SETTINGS_KEY, {})
    st.value = {"aan": bool(aan), "bewaren": min(max(int(bewaren), MIN_KEEP), MAX_KEEP)}
    return await settings(db)


def _version() -> str | None:
    try:
        from .routers.versie import installed
        return installed().get("versie")
    except Exception:  # noqa: BLE001 - de versie is extra informatie, nooit een reden om een crash te verliezen
        return None


async def _locked_row(db: AsyncSession) -> AppState:
    """De rij van de crashlog, op PostgreSQL vergrendeld tot de commit: API, worker en syslog schrijven er alle drie in."""
    await ensure_state(db, KEY, {"entries": []})
    q = select(AppState).where(AppState.key == KEY).execution_options(populate_existing=True)
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update()
    return (await db.execute(q)).scalar_one()


async def persist(db: AsyncSession, role: str) -> bool:
    """De nieuwe crashes van dit proces bewaren. True als er iets veranderde; de oproeper commit."""
    pending = logring.pending_crashes()
    if not pending:
        return False
    upto = max(c["nr"] for c in pending)
    cfg = await settings(db)
    if not cfg["aan"]:
        logring.crashes_saved(upto)
        return False
    row = await _locked_row(db)
    entries = [e for e in ((row.value or {}).get("entries") or []) if isinstance(e, dict)]
    versie = _version()
    for c in pending:
        c.pop("nr", None)
        entries.append({"id": secrets.token_hex(6), "rol": role, "versie": versie, **c})
    row.value = {"entries": entries[-cfg["bewaren"]:]}
    logring.crashes_saved(upto)
    return True


async def entries(db: AsyncSession) -> list[dict]:
    """Nieuwste eerst."""
    st = await db.get(AppState, KEY)
    items = [e for e in ((st.value or {}).get("entries") or []) if isinstance(e, dict)] if st else []
    return sorted(items, key=lambda e: str(e.get("ts") or ""), reverse=True)


async def clear(db: AsyncSession) -> int:
    row = await _locked_row(db)
    n = len((row.value or {}).get("entries") or [])
    row.value = {"entries": []}
    return n


async def export(db: AsyncSession) -> dict:
    """Voor het bestand: ook de geheimen die het dashboard kent eruit, zoals de diagnose."""
    from .diagnose import known_secrets
    from .masking import mask_tree

    known = await known_secrets(db)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return {"export": "homepage-crashlog", "versie": _version(), "gemaakt": now.isoformat(),
            "bestand": f"homepage-crashlog-{now.strftime('%Y%m%d-%H%M%S')}.json",
            "entries": mask_tree(await entries(db), known)}
