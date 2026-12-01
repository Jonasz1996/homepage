"""Ronde 28 (BACKLOG.md): lokaal aanmelden blijft het vangnet, API-tokens beter in beeld."""

import httpx
import pytest

from app import oidc as oidc_lib
from app import zonderlogin
from app.models import AppState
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
