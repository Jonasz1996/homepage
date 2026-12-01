"""Ronde 27: API-tokens (alleen lezen), Authentik-groep naar een beheerder, certificaatdrempel overal."""
from datetime import datetime, timedelta, timezone

from httpx import ASGITransport, AsyncClient

from app.main import app


def _bare() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _token(authed, name="script", **extra) -> dict:
    r = await authed.post("/api/tokens", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def test_token_leest_wat_een_kijker_ziet(authed):
    out = await _token(authed)
    assert out["token"].startswith("hp_") and out["prefix"] == out["token"][:10]
    listed = (await authed.get("/api/tokens")).json()
    assert [t["name"] for t in listed] == ["script"] and "token" not in listed[0]
    h = {"Authorization": f"Bearer {out['token']}"}
    async with _bare() as c:
        assert (await c.get("/api/layout", headers=h)).status_code == 200
        # Alleen lezen, en alleen wat een kijker mag: geen API's, geen sessies, geen schrijven.
        assert (await c.get("/api/apis", headers=h)).status_code == 403
        assert (await c.get("/api/auth/sessions", headers=h)).status_code == 403
        r = await c.put("/api/favorieten", headers={**h, "X-Requested-With": "homepage"}, json={"ids": []})
        assert r.status_code == 403
        r = await c.post("/api/pages", headers={**h, "X-Requested-With": "homepage"}, json={"name": "x"})
        assert r.status_code == 403
        # Fout token: 401.
        assert (await c.get("/api/layout", headers={"Authorization": "Bearer hp_fout"})).status_code == 401
    listed = (await authed.get("/api/tokens")).json()
    assert listed[0]["last_used_at"] is not None


async def test_token_verloopt_en_intrekken(authed):
    from sqlalchemy import update

    from app.models import ApiToken

    from .test_ntfy import _db
    out = await _token(authed, dagen=1)
    h = {"Authorization": f"Bearer {out['token']}"}
    agen, db = await _db()
    await db.execute(update(ApiToken).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
    await db.commit()
    await agen.aclose()
    async with _bare() as c:
        assert (await c.get("/api/layout", headers=h)).status_code == 401
    other = await _token(authed, name="tweede")
    assert (await authed.delete(f"/api/tokens/{other['id']}")).status_code == 200
    async with _bare() as c:
        assert (await c.get("/api/layout", headers={"Authorization": f"Bearer {other['token']}"})).status_code == 401
    assert (await authed.delete("/api/tokens/99999")).status_code == 404


async def test_token_validatie_en_grens(authed):
    from app import apitokens
    for bad in ({"name": ""}, {"name": "a\nb"}, {"name": "x", "dagen": 0}, {"name": "x" * 65}):
        assert (await authed.post("/api/tokens", json=bad)).status_code == 422, bad
    for i in range(apitokens.MAX_PER_USER):
        await _token(authed, name=f"t{i}")
    assert (await authed.post("/api/tokens", json={"name": "teveel"})).status_code == 409


async def test_fout_token_wordt_afgeremd(authed):
    async with _bare() as c:
        codes = [(await c.get("/api/layout", headers={"Authorization": f"Bearer hp_fout{i}"})).status_code
                 for i in range(40)]
    assert 401 in codes and codes[-1] == 429  # conftest wist de teller na elke test


async def test_aandacht_groep_naar_beheerder(authed):
    """Ronde 27 nr. 3: een Authentik-groep die naar een beheerder wijst, staat in Aandacht; naar een kijker niet."""
    assert (await authed.post("/api/users", json={"username": "kijkers"})).status_code == 201
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True, "groups": {"homepage-admins": "jonas",
                                                                                         "homepage-kijkers": "kijkers"}})
    assert r.status_code == 200
    items = (await authed.get("/api/attention")).json()["items"]
    titles = [i["title"] for i in items if i["key"].startswith("ssogroep:")]
    assert titles == ["Authentik-groep homepage-admins meldt aan als beheerder jonas"]
    await authed.put("/api/auth/forward/settings", json={"enabled": False, "groups": {"homepage-admins": "jonas"}})
    items = (await authed.get("/api/attention")).json()["items"]
    assert not [i for i in items if i["key"].startswith("ssogroep:")]


async def test_certificaatbadge_volgt_drempel(authed):
    """Ronde 27 nr. 4: oranje vanaf de cert_days van de check, niet altijd 14."""
    from sqlalchemy import select

    from app.models import Service, ServiceState
    from app.routers import statuspagina

    from .test_statuspagina import _db, _fill
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    agen, db = await _db()
    plex, _nas = await _fill(db)
    st = (await db.execute(select(ServiceState).where(ServiceState.service_id == plex))).scalar_one()
    st.cert_expires_at = datetime.now(timezone.utc) + timedelta(days=20, hours=1)
    await db.commit()
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films"}]})
    async with _bare() as anon:
        r = await anon.get(f"/api/openbaar/badge/{plex}/certificaat.svg")
        assert ">20 dagen<" in r.text and "#3fb950" in r.text
        svc = await db.get(Service, plex)
        svc.check = {**(svc.check or {}), "type": "http", "target": "https://x.example", "cert_days": 30}
        await db.commit()
        statuspagina._badge_cache.clear()
        r = await anon.get(f"/api/openbaar/badge/{plex}/certificaat.svg")
        assert "#d29922" in r.text
    await agen.aclose()


async def test_meldingencentrum_toont_nachtrust(authed):
    """Ronde 27 nr. 7: het meldingencentrum zegt of de nachtrust nu geldt."""
    from app.monitoring.push import TZ
    assert (await authed.get("/api/notifications?group=1")).json()["nachtrust"] is None
    h = datetime.now(TZ).hour
    r = await authed.put("/api/ntfy", json={"aan": False, "url": "https://ntfy.example", "topic": "t",
                                            "nacht_van": h, "nacht_tot": (h + 1) % 24})
    assert r.status_code == 200, r.text
    out = (await authed.get("/api/notifications?group=1")).json()["nachtrust"]
    assert out == {"van": h, "tot": (h + 1) % 24, "nu": True}


async def test_herstel_en_2fa_reset_trekken_tokens_in(authed, monkeypatch):
    """Ronde 27 nr. 8: na accountherstel of 2fa-reset werkt geen enkel API-token meer."""
    from app import beheer

    from .test_fabrieksreset import _Maker
    monkeypatch.setattr(beheer, "get_maker", lambda: _Maker())
    a = await _token(authed, name="voor-reset")
    assert await beheer.tfa_reset(None) == 0
    async with _bare() as c:
        assert (await c.get("/api/layout", headers={"Authorization": f"Bearer {a['token']}"})).status_code == 401


async def test_token_kan_geen_tokens_maken_en_kijker_niet(authed):
    from .test_alleen_lezen import _kijker
    out = await _token(authed)
    h = {"Authorization": f"Bearer {out['token']}", "X-Requested-With": "homepage"}
    async with _bare() as c:
        assert (await c.get("/api/tokens", headers=h)).status_code == 403
        assert (await c.post("/api/tokens", headers=h, json={"name": "x"})).status_code == 403
    k, _ = await _kijker(authed)
    try:
        assert (await k.post("/api/tokens", json={"name": "x"})).status_code == 403
    finally:
        await k.aclose()
