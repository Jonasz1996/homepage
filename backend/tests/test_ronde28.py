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


# --- nr. 4: melding als een token vanaf een nieuw IP komt ------------------------------------------------------------

async def test_token_nieuw_ip_melding(authed, monkeypatch):
    from app import apitokens
    from app.models import AuditLog, Notification

    from .test_zonder_login import LAN, _client
    monkeypatch.setattr(apitokens, "_gemeld", {})
    tok = (await authed.post("/api/tokens", json={"name": "gsm"})).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    async def gebruik(ip):
        async with _client(ip, headers=h) as c:
            assert (await c.get("/api/layout")).status_code == 200

    async def meldingen():
        agen, db = await _db()
        try:
            return [n.body for n in (await db.execute(select(Notification).where(
                Notification.title == "API-token vanaf nieuw IP"))).scalars()]
        finally:
            await agen.aclose()
    await gebruik(LAN)
    await gebruik(LAN)
    assert await meldingen() == []  # eerste gebruik en hetzelfde IP: niets
    await gebruik("192.168.40.77")
    (body,) = await meldingen()
    assert "gsm" in body and "192.168.40.77" in body and LAN in body
    assert (await authed.get("/api/tokens")).json()[0]["last_ip"] == "192.168.40.77"  # meteen, niet na 5 minuten
    # Heen en weer tussen twee IP's: in de audit telkens, als melding hoogstens eens per dag per IP.
    await gebruik(LAN)
    await gebruik("192.168.40.77")
    assert len(await meldingen()) == 2
    agen, db = await _db()
    n = len(list((await db.execute(select(AuditLog).where(AuditLog.action == "api_token_nieuw_ip"))).scalars()))
    await agen.aclose()
    assert n == 3


# --- nr. 5: een beheerder ziet en trekt alle tokens in ---------------------------------------------------------------

async def test_beheerder_ziet_alle_tokens(authed):
    from app.models import ApiToken, AuditLog, Notification
    from app.security import token_id

    from app.apitokens import new_token
    assert (await authed.post("/api/tokens", json={"name": "eigen"})).status_code == 201
    assert (await authed.post("/api/users", json={"username": "lezer"})).status_code == 201
    agen, db = await _db()
    lezer = (await db.execute(select(User).where(User.username == "lezer"))).scalar_one()
    plain = new_token()
    db.add(ApiToken(user_id=lezer.id, name="extensie", token_hash=token_id(plain), prefix=plain[:10]))
    await db.commit()
    await agen.aclose()

    assert [t["name"] for t in (await authed.get("/api/tokens")).json()] == ["eigen"]
    alle = (await authed.get("/api/tokens?alle=1")).json()
    assert [(t["owner"], t["name"]) for t in alle] == [("jonas", "eigen"), ("lezer", "extensie")]
    ext = next(t for t in alle if t["name"] == "extensie")
    assert (await authed.delete(f"/api/tokens/{ext['id']}")).status_code == 200
    assert [t["name"] for t in (await authed.get("/api/tokens?alle=1")).json()] == ["eigen"]
    agen, db = await _db()
    a = (await db.execute(select(AuditLog).where(AuditLog.action == "api_token_ingetrokken"))).scalar_one()
    n = (await db.execute(select(Notification).where(Notification.title == "API-token ingetrokken"))).scalar_one()
    await agen.aclose()
    assert a.detail["eigenaar"] == "lezer" and "lezer" in n.body


# --- nr. 7: wat een token mag lezen, op één plek (docs/api.md) -------------------------------------------------------

def _token_docs() -> list[str]:
    import re
    from pathlib import Path

    text = (Path(__file__).parents[2] / "docs/api.md").read_text(encoding="utf-8")
    part = text.split("## Met een API-token", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^\| `(/api/[^`]+)` \|", part, flags=re.M)


def test_docs_dekken_alles_wat_een_kijker_leest():
    """Elk GET-adres van een kijker (buiten /api/auth/, dat een token nooit mag) staat in de lijst, en omgekeerd."""
    from app import viewer
    docs = [p.split("?")[0].replace("{id}", "1") for p in _token_docs()]
    for method, rx in viewer.ALLOWED:
        if method != "GET" or rx.pattern.startswith("^/api/auth/"):
            continue
        assert any(rx.fullmatch(p) for p in docs), f"{rx.pattern} staat niet in docs/api.md (Met een API-token)"
    for p in docs:
        assert viewer.allowed("GET", p), f"docs/api.md noemt {p}, maar dat mag een kijker niet"


async def test_elk_gedocumenteerd_adres_werkt_met_een_token(authed):
    from .test_aandacht import _tiles
    from .test_ronde27 import _bare
    sid = (await _tiles(authed, ("nas", "link", {})))["nas"]
    tok = (await authed.post("/api/tokens", json={"name": "lijst"})).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    async with _bare() as c:
        for p in _token_docs():
            r = await c.get(p.replace("{id}", str(sid)), headers=h)
            assert r.status_code == 200, f"{p}: {r.status_code} {r.text[:200]}"
        assert (await c.get("/api/tokens", headers=h)).status_code == 403  # staat er niet: 403


# --- nr. 8: security ---------------------------------------------------------------------------------------------------

def test_kijker_kopie_zonder_geheimen():
    from app.apitokens import _reader
    u = User(id=7, username="jonas", password_hash="$argon2id$geheim", totp_secret="GEHEIM", totp_enabled=True,
             role="admin", oidc_sub="abc")
    r = _reader(u)
    assert r.role == "kijker" and r.password_hash == "!" and r.totp_secret is None and r.username == "jonas"


async def test_token_van_verwijderd_account(authed):
    from app.apitokens import new_token
    from app.models import ApiToken
    from app.security import token_id

    from .test_ronde27 import _bare
    uid = (await authed.post("/api/users", json={"username": "lezer"})).json()["id"]
    agen, db = await _db()
    plain = new_token()
    db.add(ApiToken(user_id=uid, name="ext", token_hash=token_id(plain), prefix=plain[:10]))
    await db.commit()
    await agen.aclose()
    h = {"Authorization": f"Bearer {plain}"}
    async with _bare() as c:
        assert (await c.get("/api/layout", headers=h)).status_code == 200
        assert (await authed.delete(f"/api/users/{uid}")).status_code == 200
        assert (await c.get("/api/layout", headers=h)).status_code == 401


async def test_token_ziet_geen_tokens_van_anderen(authed):
    from .test_ronde27 import _bare
    out = (await authed.post("/api/tokens", json={"name": "t"})).json()
    h = {"Authorization": f"Bearer {out['token']}", "X-Requested-With": "homepage"}
    async with _bare() as c:
        assert (await c.get("/api/tokens?alle=1", headers=h)).status_code == 403
        assert (await c.delete(f"/api/tokens/{out['id']}", headers=h)).status_code == 403


async def test_authentik_check_volgt_geen_omleiding(authed, monkeypatch):
    """Een discovery die omleidt (bv. naar een loginpagina van een captive portal) telt als plat, en de check gaat
    nergens anders heen."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})
    fake = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    monkeypatch.setattr(oidc, "bereikbaar", ECHT)
    monkeypatch.setattr(oidc, "client", lambda insecure=False: fake)
    monkeypatch.setattr(oidc_lib, "_cache", {})
    await _oidc()
    r = (await authed.get("/api/auth/oidc", headers=CF)).json()
    assert r["plat"] is True and r["voorkeur"] is False
    assert seen == ["https://auth.example/application/o/hp/.well-known/openid-configuration"]
