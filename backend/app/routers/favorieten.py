"""Favorieten per gebruiker: een rij tegels bovenaan elke pagina (BACKLOG J1, "één persoonlijk startscherm").

Bewaard in AppState "favorieten:<user id>" (geen migratie nodig). Ook een alleen-lezen account heeft eigen
favorieten: het ziet de tegels toch al (viewer.py)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import viewer
from ..db import get_db
from ..deps import current_user
from ..models import AppState, Service, User

router = APIRouter(prefix="/api/favorieten", tags=["favorieten"])

MAX = 40


def _key(user: User) -> str:
    return f"favorieten:{user.id}"


async def _alive(db: AsyncSession, ids: list[int], user: User) -> list[int]:
    """Alleen tegels die nog bestaan (en die deze kijker ziet), in de gekozen volgorde, zonder dubbels."""
    exist = set((await db.execute(select(Service.id).where(Service.id.in_(ids)))).scalars()) if ids else set()
    visible = await viewer.service_ids(db, user)
    if visible is not None:
        exist &= visible
    out: list[int] = []
    for i in ids:
        if i in exist and i not in out:
            out.append(i)
    return out


@router.get("")
async def read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(AppState, _key(user))
    ids = [int(i) for i in ((row.value or {}).get("ids") or []) if isinstance(i, int)] if row else []
    return {"ids": await _alive(db, ids, user)}


class FavIn(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=MAX)


@router.put("")
async def write(data: FavIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ids = await _alive(db, data.ids, user)
    row = await db.get(AppState, _key(user))
    if row is None:
        db.add(AppState(key=_key(user), value={"ids": ids}))
    else:
        row.value = {"ids": ids}
    await db.commit()
    return {"ids": ids}
