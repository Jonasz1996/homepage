"""Testronde 30/11: de teller op de bel stond op 523. Groeperen en vanzelf opruimen."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Notification
from app.monitoring import meldingen

from .test_capacity import _db


def _n(title, level="warn", key=None, days=0, source="monitor", read=False):
    now = datetime.now(timezone.utc)
    return Notification(title=title, level=level, push_key=key, source=source, ts=now - timedelta(days=days),
                        read_at=now if read else None)


async def test_opruimen_en_groeperen(authed):
    await authed.post("/api/notifications/read-all")
    agen, db = await _db()
    db.add_all([
        # Readarr ging 3 keer down en up: alleen het laatste nieuws telt.
        *[_n(f"Readarr {'down' if i % 2 == 0 else 'weer up'}", "err" if i % 2 == 0 else "ok", key="svc7") for i in range(6)],
        _n("Readarr down", "err", key="svc7"),
        # Dezelfde melding zonder push_key, alleen het getal verschilt: één groep in de lijst.
        _n("12 updates open", "info", source="updates"),
        _n("14 updates open", "info", source="updates"),
        # Oud: info na 3 dagen gelezen, een fout pas na 14.
        _n("Back-up klaar", "info", days=5, source="pbs"),
        _n("Schijf bijna vol", "err", days=5, source="hw"),
        _n("Oude fout", "err", days=20, source="hw"),
    ])
    await db.commit()

    n = await meldingen.tidy(db)
    await db.commit()
    assert n == 6 + 1 + 1  # 6 ouder nieuws over svc7, de oude info, de oude fout
    unread = {x.title for x in (await db.execute(select(Notification).where(Notification.read_at.is_(None)))).scalars()}
    assert unread == {"Readarr down", "12 updates open", "14 updates open", "Schijf bijna vol"}

    r = (await authed.get("/api/notifications?group=1")).json()
    assert r["unread"] == 3  # de teller telt groepen, zoals de lijst
    items = {i["title"]: i for i in r["items"]}
    assert items["Readarr down"]["count"] == 7 and len(items["Readarr down"]["unread_ids"]) == 1
    up = items["14 updates open"]
    assert "12 updates open" not in items and up["count"] == 2 and len(up["unread_ids"]) == 2

    r = await authed.post("/api/notifications/read", json={"ids": up["unread_ids"]})
    assert r.status_code == 200 and r.json()["unread"] == 2  # Readarr en de schijf
    # Zonder group: de gewone lijst zoals vroeger.
    plain = (await authed.get("/api/notifications?limit=200")).json()["items"]
    assert "count" not in plain[0] and len(plain) >= 12
    await agen.aclose()


async def test_lege_lijst_ids(authed):
    assert (await authed.post("/api/notifications/read", json={"ids": []})).status_code == 422
