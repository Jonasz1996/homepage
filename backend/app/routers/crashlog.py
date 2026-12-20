"""Crashlog (Beheer → Crashlog): bekijken, aan/uit, hoeveel bewaren, wissen en exporteren. Zie app/crashlog.py."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import crashlog, outside
from ..db import get_db
from ..deps import audit, current_user, recent_auth
from ..models import User

router = APIRouter(prefix="/api/crashlog", tags=["crashlog"])


class SettingsIn(BaseModel):
    aan: bool = True
    bewaren: int = Field(default=crashlog.DEFAULT_KEEP, ge=crashlog.MIN_KEEP, le=crashlog.MAX_KEEP)


async def _payload(db: AsyncSession) -> dict:
    from .overupdates import effective, load_settings, managed_by

    items = await crashlog.entries(db)
    try:
        repo = (effective(await load_settings(db)).get("repo") or {}).get("web")
    except Exception:  # noqa: BLE001 - zonder repository blijft de crashlog bruikbaar (de link naar GitHub valt weg)
        repo = None
    door = managed_by()
    return {"instellingen": await crashlog.settings(db), "entries": items, "repo": repo, "beheerd_door": door,
            "versie": crashlog._version()}


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    # Wat de API zelf nog niet bewaarde, eerst erbij: zo staat een crash van daarnet er meteen.
    if await crashlog.persist(db, "api"):
        await db.commit()
    return await _payload(db)


@router.put("/instellingen")
async def put_settings(data: SettingsIn, request: Request, user: User = Depends(recent_auth),
                       db: AsyncSession = Depends(get_db)):
    cfg = await crashlog.save_settings(db, data.aan, data.bewaren)
    await audit(db, request, user, "crashlog_instellingen", **cfg)
    await db.commit()
    return await _payload(db)


@router.delete("")
async def wipe(request: Request, user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    n = await crashlog.clear(db)
    await audit(db, request, user, "crashlog_gewist", aantal=n)
    await db.commit()
    return await _payload(db)


@router.get("/export", dependencies=[outside.guard("downloads")])
async def export(request: Request, user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    """Als JSON-bestand, met de bekende geheimen gemaskeerd (zoals de diagnose): vraagt een recente 2FA en staat van
    buitenaf uit, net als de diagnose."""
    data = await crashlog.export(db)
    await audit(db, request, user, "crashlog_export", aantal=len(data["entries"]))
    await db.commit()
    return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{data["bestand"]}"'})
