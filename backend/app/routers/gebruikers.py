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

from .. import herstel as herstel_code, viewer
from ..db import get_db
from ..deps import audit, current_user, notify, recent_auth
from ..models import Session, User
from ..security import hash_password_async

router = APIRouter(prefix="/api/users", tags=["gebruikers"])

# Zo lang geldt het tijdelijke wachtwoord van een nieuwe kijker: tijd genoeg om het door te geven.
TEMP_HOURS = 72
MAX_VIEWERS = 20


class ViewerIn(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")


def _out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role or viewer.ADMIN, "totp_enabled": u.totp_enabled,
            "temp_until": u.password_temp_until, "last_login_at": u.last_login_at, "oidc_name": u.oidc_name}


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
    return {"users": [_out(u) for u in users], "temp_hours": TEMP_HOURS}


@router.post("", status_code=201)
async def create_viewer(data: ViewerIn, request: Request, user: User = Depends(recent_auth),
                        db: AsyncSession = Depends(get_db)):
    name = data.username.strip()
    if (await db.execute(select(User.id).where(func.lower(User.username) == name.lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Er bestaat al een account {name}")
    n = (await db.execute(select(func.count()).select_from(User).where(User.role == viewer.KIJKER))).scalar_one()
    if n >= MAX_VIEWERS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Hoogstens {MAX_VIEWERS} alleen-lezen accounts")
    u = User(username=name, password_hash="!", role=viewer.KIJKER)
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
    await db.delete(u)
    await audit(db, request, user, "kijker_verwijderd", kijker=name)
    await db.commit()
    return {"ok": True}
