"""Ronde 28 (BACKLOG.md): lokaal aanmelden blijft het vangnet, API-tokens beter in beeld."""

import httpx
from sqlalchemy import select
import pytest

from app import oidc as oidc_lib
from app import zonderlogin
from app.models import AppState, User
from app.routers import oidc

from .test_buitenaf import CF, _db


async def _oidc(**extra) -> None:
    agen, db = await _db()
    db.add(AppState(key="oidc", value={"enabled": True, "issuer": "https://auth.example/application/o/hp/",
                                       "client_id": "homepage", "label": "Authentik", **extra}))
    await db.commit()
    await agen.aclose()


# --- nr. 1: Authentik plat, het loginscherm stuurt niet door ---------------------------------------------------------

@pytest.fixture
def echte_check(monkeypatch):
    """Het echte bereikbaar() (conftest zet het op "altijd"), met een nep-Authentik via httpx.MockTransport."""
    calls = {"n": 0, "ok": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if not calls["ok"]:
            raise httpx.ConnectError("plat", request=request)
        return httpx.Response(200, json={"issuer": "https://auth.example/application/o/hp/",
                                         "authorization_endpoint": "https://auth.example/a",
                                         "token_endpoint": "https://auth.example/t"})

    fake = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(oidc, "bereikbaar", ECHT)
    monkeypatch.setattr(oidc, "client", lambda insecure=False: fake)
    monkeypatch.setattr(oidc_lib, "_cache", {})
    return calls


ECHT = oidc.bereikbaar


async def test_authentik_plat_geen_doorsturen(authed, echte_check):
    await _oidc()
    r = (await authed.get("/api/auth/oidc", headers=CF)).json()
    assert r["enabled"] and r["buiten"] and r["plat"] is True and r["voorkeur"] is False
    assert echte_check["n"] == 1
    # Binnen 30 s geen nieuwe poging: een loginscherm dat ververst, belast Authentik (of de time-out) niet.
    assert (await authed.get("/api/auth/oidc", headers=CF)).json()["plat"] is True
    assert echte_check["n"] == 1


async def test_authentik_terug_dan_weer_doorsturen(authed, echte_check):
    await _oidc()
    assert (await authed.get("/api/auth/oidc", headers=CF)).json()["plat"] is True
    echte_check["ok"] = True
    oidc._plat.clear()  # de 30 s zijn voorbij
    r = (await authed.get("/api/auth/oidc", headers=CF)).json()
    assert r["plat"] is False and r["voorkeur"] is True


async def test_thuis_geen_check(authed, echte_check, monkeypatch):
    """Thuis is Authentik maar een knop: dan hoeft het loginscherm niets na te vragen."""
    monkeypatch.setattr(zonderlogin, "DEFAULT", "thuis")
    await _oidc()
    r = (await authed.get("/api/auth/oidc")).json()
    assert r["plat"] is False and r["voorkeur"] is False
    assert echte_check["n"] == 0


# --- nr. 2: Aandacht als geen beheerder nog zonder Authentik binnenkan -----------------------------------------------

async def _set_user(username: str, **fields) -> None:
    agen, db = await _db()
    u = (await db.execute(select(User).where(User.username == username))).scalar_one()
    for k, v in fields.items():
        setattr(u, k, v)
    await db.commit()
    await agen.aclose()


async def _lokaal() -> list[dict]:
    """De bron rechtstreeks: met 2FA uit kan de sessie van de test zelf Aandacht niet meer vragen."""
    from datetime import datetime, timezone

    from app import attention
    agen, db = await _db()
    try:
        return await attention.lokale_beheerder(db, datetime.now(timezone.utc), {})
    finally:
        await agen.aclose()


async def test_aandacht_geen_lokale_beheerder(authed):
    assert await _lokaal() == []  # zonder SSO: niets
    await _oidc()
    assert await _lokaal() == []  # jonas heeft wachtwoord en 2FA
    keys = {i["key"] for i in (await authed.get("/api/attention")).json()["items"]}
    assert "lokale-beheerder" not in keys
    await _set_user("jonas", totp_enabled=False)
    (it,) = await _lokaal()
    assert it["key"] == "lokale-beheerder" and it["level"] == "err" and "OIDC" in it["text"]


async def test_aandacht_kijker_telt_niet(authed):
    """Een kijker met wachtwoord en 2FA kan niets beheren: telt niet als vangnet."""
    r = await authed.post("/api/users", json={"username": "lezer"})
    assert r.status_code == 201, r.text
    await _set_user("lezer", password_hash="$argon2id$x", totp_enabled=True)
    await _oidc()
    await _set_user("jonas", totp_enabled=False)
    assert [i["key"] for i in await _lokaal()] == ["lokale-beheerder"]


# --- nr. 3: Aandacht als een API-token binnenkort vervalt -------------------------------------------------------------

async def _token_vervalt(name: str, delta) -> None:
    from datetime import datetime, timezone

    from app.models import ApiToken
    agen, db = await _db()
    t = (await db.execute(select(ApiToken).where(ApiToken.name == name))).scalar_one()
    t.expires_at = datetime.now(timezone.utc) + delta
    await db.commit()
    await agen.aclose()


async def test_aandacht_token_vervalt(authed):
    from datetime import timedelta

    assert (await authed.post("/api/tokens", json={"name": "ext", "dagen": 30})).status_code == 201
    assert (await authed.post("/api/tokens", json={"name": "altijd"})).status_code == 201

    def toks(r):
        return [i for i in r.json()["items"] if i["key"].startswith("apitoken:")]
    assert toks(await authed.get("/api/attention")) == []  # 30 dagen: nog niets
    await _token_vervalt("ext", timedelta(days=3))
    (it,) = toks(await authed.get("/api/attention"))
    assert it["level"] == "warn" and "ext" in it["title"] and "vervalt over 3 dagen" in it["title"]
    assert it["fix"] == {"window": "security", "tab": "tokens"}
    await _token_vervalt("ext", timedelta(days=-2))
    (it,) = toks(await authed.get("/api/attention"))
    assert "verlopen" in it["title"]
    await _token_vervalt("ext", timedelta(days=-9))  # na een week weg
    assert toks(await authed.get("/api/attention")) == []
