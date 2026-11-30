"""Meldingen vanzelf opruimen en groeperen, zodat de teller op de bel zegt hoeveel dingen je nog moet bekijken en
niet hoeveel berichten er ooit kwamen (testronde 30/11: 523).

- Een melding over een storing waarover al nieuwer nieuws is (dezelfde push_key: "svc12 down" en daarna "svc12 up"),
  telt als gelezen: alleen het laatste over die storing blijft ongelezen.
- Info en herstel (ok) die je na READ_INFO_DAYS nog niet las: gelezen. Waarschuwingen en fouten na READ_ALERT_DAYS.
- De teller telt groepen: dezelfde storing, of dezelfde soort melding (bron + titel zonder cijfers), telt één keer.

Gelezen meldingen gaan na 30 dagen weg (engine.housekeeping). Gelezen zetten verandert niets aan web push: dat volgt
pushed_at, niet read_at."""

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Notification

READ_INFO_DAYS = 3
READ_ALERT_DAYS = 14

_DIGITS = re.compile(r"\d+([.,:]\d+)*")


def key_of(push_key: str | None, source: str | None, title: str | None) -> str:
    """Wat bij elkaar hoort: dezelfde storing (push_key), anders dezelfde bron en titel zonder cijfers en tijden."""
    if push_key:
        return f"k:{push_key}"
    return f"t:{source}|{_DIGITS.sub('#', title or '').strip().lower()}"


def group_key(n: Notification) -> str:
    return key_of(n.push_key, n.source, n.title)


async def tidy(db: AsyncSession, now: datetime | None = None) -> int:
    """Zet wat niet meer telt op gelezen. Geeft het aantal terug."""
    now = now or datetime.now(timezone.utc)
    total = 0
    # Nieuwer nieuws over dezelfde storing: de oudere ongelezen meldingen ervan zijn gelezen.
    newest = (select(Notification.push_key, func.max(Notification.id).label("top"))
              .where(Notification.push_key.is_not(None)).group_by(Notification.push_key).subquery())
    stale = (await db.execute(
        select(Notification.id).join(newest, Notification.push_key == newest.c.push_key)
        .where(Notification.read_at.is_(None), Notification.id < newest.c.top))).scalars().all()
    for i in range(0, len(stale), 500):
        r = await db.execute(update(Notification).where(Notification.id.in_(stale[i:i + 500])).values(read_at=now))
        total += r.rowcount or 0
    r = await db.execute(update(Notification).where(
        Notification.read_at.is_(None), Notification.level.in_(("info", "ok")),
        Notification.ts < now - timedelta(days=READ_INFO_DAYS)).values(read_at=now))
    total += r.rowcount or 0
    r = await db.execute(update(Notification).where(
        Notification.read_at.is_(None), Notification.ts < now - timedelta(days=READ_ALERT_DAYS)).values(read_at=now))
    total += r.rowcount or 0
    return total


def grouped(rows: list[Notification], limit: int) -> list[dict]:
    """De meldingen (nieuwste eerst) per groep: de nieuwste van elke groep met hoeveel er waren en welke nog
    ongelezen zijn. Zo staat "Readarr down" × 40 één keer in de lijst."""
    out: dict[str, dict] = {}
    for n in rows:
        key = group_key(n)
        g = out.get(key)
        if g is None:
            if len(out) >= limit:
                continue
            g = out[key] = {"id": n.id, "ts": n.ts, "level": n.level, "title": n.title, "body": n.body,
                            "source": n.source, "service_id": n.service_id, "read": n.read_at is not None,
                            "count": 0, "unread_ids": []}
        g["count"] += 1
        if n.read_at is None:
            g["unread_ids"].append(n.id)
            g["read"] = False
    return list(out.values())
