from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..deps import current_user
from ..models import AppState, Notification, PushQueue, User
from ..monitoring import meldingen

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


async def _unread(db: AsyncSession) -> int:
    """Hoeveel groepen ongelezen zijn: dezelfde storing of dezelfde melding telt één keer (meldingen.py)."""
    rows = (await db.execute(select(Notification.push_key, Notification.source, Notification.title)
                             .where(Notification.read_at.is_(None)).limit(5000))).all()
    return len({meldingen.key_of(*r) for r in rows})


async def badge(db: AsyncSession) -> dict:
    """Voor het overzicht: hoeveel meldingen ongelezen zijn, en de nieuwste (of None)."""
    n = (await db.execute(select(Notification).order_by(Notification.id.desc()).limit(1))).scalar_one_or_none()
    return {"unread": await _unread(db),
            "newest": {"id": n.id, "level": n.level, "read": n.read_at is not None, "title": n.title} if n else None}


async def nachtrust(db: AsyncSession) -> dict | None:
    """Ronde 27 nr. 7: de nachtrust uit ⚙ ntfy, en of ze nu geldt (dan komt alleen rood meteen op gsm en ntfy)."""
    from ..monitoring import ntfy

    st = await db.get(AppState, ntfy.STATE_KEY)
    cfg = ntfy.settings(st.value if st else None)
    van, tot = cfg.get("nacht_van"), cfg.get("nacht_tot")
    if not isinstance(van, int) or not isinstance(tot, int) or van == tot:
        return None
    return {"van": van, "tot": tot, "nu": ntfy.in_night(cfg, datetime.now(timezone.utc))}


@router.get("")
async def list_notifications(limit: int = 50, group: bool = False, user: User = Depends(current_user),
                             db: AsyncSession = Depends(get_db)):
    """De nieuwste meldingen. Met group: per groep (dezelfde storing of melding), met count en unread_ids, uit de
    laatste 1000 meldingen."""
    limit = min(max(limit, 1), 200)
    rows = (await db.execute(
        select(Notification).order_by(Notification.id.desc()).limit(1000 if group else limit)
    )).scalars().all()
    unread = await _unread(db)
    if group:
        return {"unread": unread, "items": meldingen.grouped(list(rows), limit), "nachtrust": await nachtrust(db)}
    return {
        "unread": unread,
        "items": [
            {"id": n.id, "ts": n.ts, "level": n.level, "title": n.title, "body": n.body,
             "source": n.source, "service_id": n.service_id, "read": n.read_at is not None}
            for n in rows
        ],
    }


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=1000)


@router.post("/read")
async def read_many(data: IdsIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Een hele groep in één keer gelezen (de unread_ids uit de gegroepeerde lijst)."""
    await db.execute(update(Notification).where(Notification.id.in_(data.ids), Notification.read_at.is_(None))
                     .values(read_at=datetime.now(timezone.utc)))
    await db.commit()
    return {"ok": True, "unread": await _unread(db)}


@router.post("/read-all")
async def read_all(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(update(Notification).where(Notification.read_at.is_(None))
                     .values(read_at=datetime.now(timezone.utc)))
    await db.commit()
    return {"ok": True}


@router.post("/{notification_id}/read")
async def read_one(notification_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(update(Notification).where(Notification.id == notification_id)
                     .values(read_at=datetime.now(timezone.utc)))
    await db.commit()
    return {"ok": True}


@router.delete("")
async def clear_read(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Gelezen meldingen wissen, behalve wat nog naar je gsm moet: anders kan wie inlogt "Login vanaf nieuw IP" wissen
    voor de worker het verstuurt (elke 5 s), en krijg jij het nooit te zien. Die blijven staan tot ze verstuurd zijn."""
    read = Notification.read_at.is_not(None)
    waiting = or_(Notification.pushed_at.is_(None), Notification.id.in_(
        select(PushQueue.notification_id).where(PushQueue.notification_id.is_not(None))))
    kept = (await db.execute(select(func.count()).select_from(Notification).where(read, waiting))).scalar_one()
    await db.execute(delete(Notification).where(read, ~waiting))
    await db.commit()
    return {"ok": True, "kept": kept}


# Voor een tik op een pushbericht: /?open=melding&n=<id> opent dezelfde plek als in het meldingencentrum.
@router.get("/{notification_id}")
async def get_notification(notification_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    n = await db.get(Notification, notification_id)
    if n is None:
        raise HTTPException(404, "Melding niet gevonden (al gewist?)")
    return {"id": n.id, "ts": n.ts, "level": n.level, "title": n.title, "body": n.body,
            "source": n.source, "service_id": n.service_id, "read": n.read_at is not None}
