"""Alleen-lezen accounts beheren (Instellingen → Beveiliging → gebruikers; zie viewer.py).

Een beheerder maakt een kijker met een tijdelijk wachtwoord. De kijker logt daarmee in, kiest een eigen wachtwoord en
stelt 2FA in, zoals na accountherstel. Een kijker ziet alleen de tegels en hun status. Een beheerder kan hier geen
andere beheerder maken of verwijderen: het dashboard heeft er één (de eerste gebruiker).
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import herstel as herstel_code, plugins, viewer
from ..db import get_db
from ..deps import audit, current_user, notify, recent_auth
from ..models import AppState, Page, Session, User
from ..schemas import MAX_TAGS, clean_tags
from ..security import hash_password_async

router = APIRouter(prefix="/api/users", tags=["gebruikers"])

# Zo lang geldt het tijdelijke wachtwoord van een nieuwe kijker: tijd genoeg om het door te geven.
TEMP_HOURS = 72
MAX_VIEWERS = 20


class ViewerIn(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")


def _out(u: User, chosen: dict | None = None, tags: dict | None = None) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role or viewer.ADMIN, "totp_enabled": u.totp_enabled,
            "temp_until": u.password_temp_until, "last_login_at": u.last_login_at, "oidc_name": u.oidc_name,
            # Ronde 7 nr. 3: de pagina's die deze kijker ziet; leeg = alle.
            "paginas": list((chosen or {}).get(str(u.id)) or []),
            # Plugin Tegels per groep: alleen tegels met een van deze tags; leeg = alle.
            "tags": list((tags or {}).get(str(u.id)) or [])}


async def _viewer(db: AsyncSession, user_id: int) -> User:
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gebruiker niet gevonden")
    if not viewer.is_viewer(u):
        raise HTTPException(status.HTTP_409_CONFLICT, "Alleen een alleen-lezen account kan hier aangepast worden")
    return u


async def _temp_password(u: User) -> str:
    pw = herstel_code.groepjes()
    u.password_hash = await hash_password_async(pw)
    u.password_temp_until = datetime.now(timezone.utc) + timedelta(hours=TEMP_HOURS)
    u.totp_enabled = False
    u.totp_secret = None
    u.totp_last_step = None
    return pw


@router.get("")
async def list_users(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    users = (await db.execute(select(User).order_by(User.id))).scalars().all()
    chosen, tags = await viewer.chosen_pages(db), await viewer.chosen_tags(db)
    return {"users": [_out(u, chosen, tags) for u in users], "temp_hours": TEMP_HOURS}


class PagesIn(BaseModel):
    paginas: list[int] = Field(default_factory=list, max_length=200)


async def _set_pages(db: AsyncSession, user_id: int, ids: list[int] | None) -> dict:
    row = await db.get(AppState, viewer.PAGES_KEY)
    value = dict(row.value or {}) if row else {}
    if ids:
        value[str(user_id)] = ids
    else:
        value.pop(str(user_id), None)
    if row is None:
        db.add(AppState(key=viewer.PAGES_KEY, value=value))
    else:
        row.value = value
    return value


@router.put("/{user_id}/paginas")
async def set_viewer_pages(user_id: int, data: PagesIn, request: Request, user: User = Depends(recent_auth),
                           db: AsyncSession = Depends(get_db)):
    """Welke pagina's deze kijker ziet (ronde 7 nr. 3). Een lege lijst: alle pagina's."""
    u = await _viewer(db, user_id)
    want = list(dict.fromkeys(data.paginas))
    exist = set((await db.execute(select(Page.id).where(Page.id.in_(want)))).scalars()) if want else set()
    if len(exist) != len(want):
        raise HTTPException(422, "Onbekende pagina")
    names = [n for n, in (await db.execute(select(Page.name).where(Page.id.in_(want)).order_by(Page.position)))]
    chosen = await _set_pages(db, u.id, want)
    await audit(db, request, user, "kijker_paginas", kijker=u.username, paginas=", ".join(names) or "alle")
    await db.commit()
    return _out(u, chosen, await viewer.chosen_tags(db))


async def _set_tags(db: AsyncSession, user_id: int, tags: list[str] | None) -> dict:
    row = await db.get(AppState, viewer.TAGS_KEY)
    value = dict(row.value or {}) if row else {}
    if tags:
        value[str(user_id)] = tags
    else:
        value.pop(str(user_id), None)
    if row is None:
        db.add(AppState(key=viewer.TAGS_KEY, value=value))
    else:
        row.value = value
    return value


class TagsIn(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)


@router.put("/{user_id}/tags", dependencies=[plugins.guard("groeptegels")])
async def set_viewer_tags(user_id: int, data: TagsIn, request: Request, user: User = Depends(recent_auth),
                          db: AsyncSession = Depends(get_db)):
    """Plugin Tegels per groep: deze kijker ziet alleen tegels met een van deze tags. Een lege lijst: alle tegels."""
    u = await _viewer(db, user_id)
    try:
        want = clean_tags(data.tags, strict=True)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    value = await _set_tags(db, u.id, want)
    await audit(db, request, user, "kijker_tags", kijker=u.username, tags=", ".join(want) or "alle")
    await db.commit()
    return _out(u, await viewer.chosen_pages(db), value)


@router.post("", status_code=201)
async def create_viewer(data: ViewerIn, request: Request, user: User = Depends(recent_auth),
                        db: AsyncSession = Depends(get_db)):
    name = data.username.strip()
    if (await db.execute(select(User.id).where(func.lower(User.username) == name.lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Er bestaat al een account {name}")
    n = (await db.execute(select(func.count()).select_from(User).where(User.role == viewer.KIJKER))).scalar_one()
    if n >= MAX_VIEWERS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Hoogstens {MAX_VIEWERS} alleen-lezen accounts")
    # "!" is geen geldige hash: zo kan niemand inloggen tot _temp_password er een echt wachtwoord zet.
    u = User(username=name, password_hash="!", role=viewer.KIJKER)  # noqa: S106
    pw = await _temp_password(u)
    db.add(u)
    await db.flush()
    await audit(db, request, user, "kijker_aangemaakt", kijker=name)
    notify(db, "Alleen-lezen account aangemaakt", f"{user.username} maakte het account {name} (alleen de tegels en hun "
           "status, geen acties of instellingen).", level="info", source="auth")
    await db.commit()
    return {**_out(u), "password": pw}


@router.post("/{user_id}/reset")
async def reset_viewer(user_id: int, request: Request, user: User = Depends(recent_auth),
                       db: AsyncSession = Depends(get_db)):
    """Een nieuw tijdelijk wachtwoord: 2FA uit en alle sessies van die kijker afgemeld."""
    u = await _viewer(db, user_id)
    pw = await _temp_password(u)
    await db.execute(delete(Session).where(Session.user_id == u.id))
    await audit(db, request, user, "kijker_reset", kijker=u.username)
    await db.commit()
    return {**_out(u), "password": pw}


@router.delete("/{user_id}")
async def delete_viewer(user_id: int, request: Request, user: User = Depends(recent_auth),
                        db: AsyncSession = Depends(get_db)):
    u = await _viewer(db, user_id)
    name = u.username
    await _set_pages(db, u.id, None)
    await _set_tags(db, u.id, None)
    await db.delete(u)
    await audit(db, request, user, "kijker_verwijderd", kijker=name)
    await db.commit()
    return {"ok": True}
