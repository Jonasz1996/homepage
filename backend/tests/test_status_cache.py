"""Ronde 10 nr. 10: twee tabbladen krijgen binnen 2 s hetzelfde statusantwoord, zonder de zware vragen opnieuw; elke
schrijfactie maakt het meteen ongeldig."""
from app.routers import monitoring


async def test_tweede_vraag_uit_de_cache(authed, monkeypatch):
    calls = []
    real = monitoring._all_status

    async def counted(db):
        calls.append(1)
        return await real(db)
    monkeypatch.setattr(monitoring, "_all_status", counted)
    a = (await authed.get("/api/status")).json()
    b = (await authed.get("/api/status")).json()
    assert a == b and len(calls) == 1


async def test_schrijven_maakt_ongeldig(authed, monkeypatch):
    calls = []
    real = monitoring._all_status

    async def counted(db):
        calls.append(1)
        return await real(db)
    monkeypatch.setattr(monitoring, "_all_status", counted)
    await authed.get("/api/status")
    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    assert page
    await authed.get("/api/status")
    assert len(calls) == 2


async def test_verlopen(authed, monkeypatch):
    calls = []
    real = monitoring._all_status

    async def counted(db):
        calls.append(1)
        return await real(db)
    monkeypatch.setattr(monitoring, "_all_status", counted)
    monkeypatch.setattr(monitoring, "STATUS_TTL", 0.0)
    await authed.get("/api/status")
    await authed.get("/api/status")
    assert len(calls) == 2
