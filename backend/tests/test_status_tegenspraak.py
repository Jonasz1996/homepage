"""Testronde 30/11: "Firewall" en "Guest" toonden 2.2 ms én "Status Down". De eigen check wint, het veld waarschuwt."""

import httpx

from app.models import ServiceState
from app.monitoring import clusterforge
from app.monitoring.checks import HttpClients
from app.routers import integrations as router

from .test_clusterforge_apps import Fake, _services, _setup


class Down(Fake):
    def __call__(self, request):
        r = super().__call__(request)
        if request.url.path == "/api/dashboard/v2/apps/plex":
            data = r.json()
            data["fields"][0] = {"key": "status", "label": "Status", "value": "Down", "level": "down"}
            return httpx.Response(200, json=data)
        return r


async def _plex_fields(authed, monkeypatch, state):
    agen, db, conn = await _setup()
    await clusterforge.run_sync(db, HttpClients(httpx.MockTransport(Down())))
    await db.commit()
    plex = (await _services(db))["Plex"]
    if state:
        db.add(ServiceState(service_id=plex.id, status=state, latency_ms=2.2))
        await db.commit()
    await agen.aclose()
    router._cache.clear()
    monkeypatch.setattr(router, "clients", HttpClients(httpx.MockTransport(Down())))
    r = await authed.get("/api/widgets")
    assert r.status_code == 200, r.text
    return r.json()[str(plex.id)]["fields"]


async def test_eigen_check_up_dan_waarschuwing(authed, monkeypatch):
    first = (await _plex_fields(authed, monkeypatch, "up"))[0]
    assert first["level"] == "warn" and first["label"] == "ClusterForge" and first["value"] == "Down"
    assert "eigen check" in first["title"]


async def test_eigen_check_down_blijft_rood(authed, monkeypatch):
    first = (await _plex_fields(authed, monkeypatch, "down"))[0]
    assert first == {"label": "Status", "value": "Down", "level": "err"}


def test_eigen_check():
    assert router.own_check({"type": "http"}) and router.own_check({"type": "ping"})
    assert not router.own_check({"type": "api"}) and not router.own_check({"type": "push"})
    assert not router.own_check({"type": "tcp", "paused": True}) and not router.own_check({})
