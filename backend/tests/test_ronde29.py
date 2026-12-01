"""Ronde 29 (BACKLOG.md): ontkoppelen dat echt ontkoppelt, en API-tokens die je kunt beperken, vernieuwen en afremmen."""

from datetime import datetime, timedelta, timezone

import pyotp
from sqlalchemy import select

from app.models import Session, User

from .test_buitenaf import _db
from .test_later_oidc import SETTINGS, _link, provider  # noqa: F401 (fixture)


# --- nr. 1: Authentik ontkoppelen meldt die sessies af ---------------------------------------------------------------

async def _sessie(sid: str, method: str, group: str | None = None) -> None:
    agen, db = await _db()
    jonas = (await db.execute(select(User).where(User.username == "jonas"))).scalar_one()
    now = datetime.now(timezone.utc)
    db.add(Session(id=sid, user_id=jonas.id, mfa_ok=True, created_at=now, auth_at=now,
                   expires_at=now + timedelta(hours=8), method=method, via_group=group))
    await db.commit()
    await agen.aclose()


async def _ids() -> set[str]:
    agen, db = await _db()
    try:
        return set((await db.execute(select(Session.id))).scalars())
    finally:
        await agen.aclose()


async def test_ontkoppelen_meldt_authentik_sessies_af(authed, provider):  # noqa: F811
    await authed.put("/api/auth/oidc/settings", json=SETTINGS)
    await _link(authed, provider)
    await _sessie("via-authentik-gsm", "authentik")
    await _sessie("via-groep", "authentik", group="kijkers")  # hoort bij de groep, niet bij de koppeling
    await _sessie("met-wachtwoord", "password")
    voor = await _ids()
    r = await authed.post("/api/auth/reauth", json={"code": pyotp.TOTP(authed.totp_secret).now()})
    assert r.status_code == 200, r.text
    assert (await authed.delete("/api/auth/oidc/link")).status_code == 200
    na = await _ids()
    assert voor - na == {"via-authentik-gsm"}
    assert {"via-groep", "met-wachtwoord"} <= na
    assert (await authed.get("/api/auth/state")).json()["user"]  # je eigen sessie blijft
