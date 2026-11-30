"""Eén trage integratie houdt /api/widgets niet meer op (BACKLOG ronde 1, punt 1)."""

import asyncio

import httpx

from app.monitoring import clusterforge
from app.monitoring.checks import HttpClients
from app.routers import integrations as router

from .test_clusterforge_apps import Fake, _services, _setup


async def test_trage_tegel_wacht_niet(authed, monkeypatch):
    agen, db, conn = await _setup()
    await clusterforge.run_sync(db, HttpClients(httpx.MockTransport(Fake())))
    await db.commit()
    s = await _services(db)
    plex, home = s["Plex"], s["Homepage"]
    await agen.aclose()
    router._cache.clear()
    # Module-brede stand van eerdere tests: met PostgreSQL kan een vorige test dezelfde id gebruikt hebben, en dan
    # zou de trage tegel zijn "vorige stand" tonen in plaats van "te traag".
    router._last_good.clear()
    router._running.clear()
    monkeypatch.setattr(router, "clients", HttpClients(httpx.MockTransport(Fake())))
    monkeypatch.setattr(router, "WIDGET_TIMEOUT", 0.2)
    gate = asyncio.Event()
    real = router._fields

    async def fields(i):
        if i.config.get("app") == "plex":
            await gate.wait()
        return await real(i)

    monkeypatch.setattr(router, "_fields", fields)
    r = (await authed.get("/api/widgets")).json()
    assert r[str(plex.id)]["slow"] is True and "Te traag" in r[str(plex.id)]["error"]
    assert not r[str(home.id)].get("slow")  # de rest komt gewoon (hier een 404 van de nep-API, maar meteen)
    started = next(t for (sid, _), t in router._running.items() if sid == plex.id)
    # De volgende ronde start niets nieuws, en zodra de trage klaar is, staat hij in de cache.
    await authed.get("/api/widgets")
    assert [t for (sid, _), t in router._running.items() if sid == plex.id] == [started]
    gate.set()
    await started
    r = (await authed.get("/api/widgets")).json()
    assert "fields" in r[str(plex.id)]
    assert not any(sid == plex.id for sid, _ in router._running)


async def test_trage_tegel_houdt_vorige_stand(monkeypatch):
    monkeypatch.setattr(router, "WIDGET_TIMEOUT", 0.05)
    router._last_good[424242] = {"fields": [{"label": "CPU", "value": "5%", "level": None}]}

    class S:
        id = 424242
        type, url, config, secrets, api_id, __dict__ = "x", None, {}, None, None, {}

    async def slow(*_):
        await asyncio.sleep(1)
        return {"fields": []}

    monkeypatch.setattr(router, "_cached", slow)
    data = await router._summary_within(S(), asyncio.Semaphore(1))
    assert data["stale"] is True and data["fields"][0]["value"] == "5%"
    for k in [k for k in router._running if k[0] == 424242]:
        router._running.pop(k).cancel()
    router._last_good.pop(424242)
