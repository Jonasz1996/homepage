"""Openbare statuspagina (BACKLOG ronde 1 nr. 2), zoals de statuspagina van Uptime Kuma.

Opt-in en alleen-lezen. Je kiest welke tegels erop staan; een bezoeker zonder login ziet per tegel alleen de naam die je
koos, up/down/onderhoud en de uptime over 24 uur en 7 dagen. Geen adressen, foutmeldingen, notities of groepen.

- GET /api/openbaar/status: de gegevens voor de pagina /status (geen login; 404 als de pagina uit staat).
- GET/PUT /api/statuspagina: aan/uit, titel en de tegels (beheerder).

Van buitenaf komt /status alleen binnen als NPM (of de tunnel) het doorlaat; zonder login is dit het enige wat je
dan over je services ziet."""

import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..deps import audit, current_user
from ..models import AppState, Service, ServiceState, User
from ..monitoring import rollup

router = APIRouter(tags=["statuspagina"])

KEY = "statuspagina"
MAX_TILES = 100
CACHE_S = 30
_cache: dict[int, tuple[float, dict]] = {}


async def settings(db: AsyncSession) -> dict:
    row = await db.get(AppState, KEY)
    v = dict(row.value or {}) if row else {}
    return {"enabled": bool(v.get("enabled")), "title": v.get("title") or "Status",
            "intro": v.get("intro") or "", "tiles": list(v.get("tiles") or [])}


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def _state(s: Service, st: ServiceState | None, now: datetime) -> str:
    if s.maintenance_until is not None and _utc(s.maintenance_until) > now:
        return "onderhoud"
    if not (s.check or {}).get("type") or (s.check or {}).get("paused") or st is None:
        return "onbekend"
    return {"up": "up", "down": "down"}.get(st.status, "onbekend")


async def build(db: AsyncSession, cfg: dict, now: datetime | None = None) -> dict:
    """Wat de openbare pagina toont. Alleen de gekozen tegels, met de naam die je ervoor koos."""
    now = now or datetime.now(timezone.utc)
    wanted = {int(t["id"]): t for t in cfg["tiles"] if str(t.get("id", "")).isdigit()}
    services = {s.id: s for s in (await db.execute(select(Service).where(Service.id.in_(wanted)))).scalars()}
    states = {s.service_id: s for s in (await db.execute(
        select(ServiceState).where(ServiceState.service_id.in_(wanted)))).scalars()}
    day = await rollup.totals(db, now - timedelta(hours=24), hourly=False)
    week = await rollup.totals(db, now - timedelta(days=7))
    out = []
    for sid, t in wanted.items():
        s = services.get(sid)
        if s is None:
            continue
        state = _state(s, states.get(sid), now)
        out.append({"name": (t.get("name") or s.name)[:80], "status": state,
                    "uptime_24h": day[(sid, 0)].uptime if (sid, 0) in day else None,
                    "uptime_7d": week[(sid, 0)].uptime if (sid, 0) in week else None,
                    "onderhoud_tot": _utc(s.maintenance_until).isoformat() if state == "onderhoud" else None})
    down = sum(1 for x in out if x["status"] == "down")
    overall = "storing" if down else "onderhoud" if any(x["status"] == "onderhoud" for x in out) else "ok"
    return {"title": cfg["title"], "intro": cfg["intro"], "at": now.isoformat(), "overall": overall, "down": down,
            "services": out}


@router.get("/api/openbaar/status")
async def public_status(response: Response, db: AsyncSession = Depends(get_db)):
    cfg = await settings(db)
    if not cfg["enabled"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Geen statuspagina")
    key = id(db.bind)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        data = hit[1]
    else:
        data = await build(db, cfg)
        _cache.clear()
        _cache[key] = (time.monotonic() + CACHE_S, data)
    response.headers["Cache-Control"] = f"public, max-age={CACHE_S}"
    return data


@router.get("/api/statuspagina")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await settings(db)


class TileIn(BaseModel):
    id: int
    name: str = Field(default="", max_length=80)


class SettingsIn(BaseModel):
    enabled: bool = False
    title: str = Field(default="Status", max_length=80)
    intro: str = Field(default="", max_length=500)
    tiles: list[TileIn] = Field(default_factory=list, max_length=MAX_TILES)


@router.put("/api/statuspagina")
async def write(data: SettingsIn, request: Request, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)):
    ids = [t.id for t in data.tiles]
    known = set((await db.execute(select(Service.id).where(Service.id.in_(ids)))).scalars())
    tiles = [{"id": t.id, "name": t.name.strip()} for t in data.tiles if t.id in known]
    value = {"enabled": data.enabled, "title": data.title.strip() or "Status", "intro": data.intro.strip(),
             "tiles": tiles}
    row = await db.get(AppState, KEY)
    if row is None:
        db.add(AppState(key=KEY, value=value))
    else:
        row.value = value
    await audit(db, request, user, "statuspagina", enabled=data.enabled, tiles=len(tiles))
    await db.commit()
    _cache.clear()
    return await settings(db)
