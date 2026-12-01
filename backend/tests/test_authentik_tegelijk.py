"""Ronde 15 nr. 5: het mini dashboard van Authentik vraagt tegelijk, met een grens, en geeft dezelfde fout als vroeger."""
import asyncio

import httpx
import pytest

from app.integrations import authentik
from app.integrations.authentik import Authentik
from app.integrations.base import IntegrationError


async def test_tegelijk_met_grens(monkeypatch):
    monkeypatch.setattr(authentik, "DETAIL_PARALLEL", 3)
    busy = peak = 0

    async def handler(req: httpx.Request):
        nonlocal busy, peak
        busy += 1
        peak = max(peak, busy)
        await asyncio.sleep(0.02)
        busy -= 1
        if req.url.path == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if req.url.path == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    assert d["sections"][0]["title"] == "Authentik"
    assert 1 < peak <= 3


async def test_fout_van_de_versie():
    def handler(req: httpx.Request):
        if req.url.path == "/api/v3/admin/version/":
            return httpx.Response(401, json={"detail": "Token invalid/expired"})
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(IntegrationError) as e:
            await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    assert "401" in str(e.value)


async def test_check_tegelijk():
    """Ronde 16 nr. 9: de check van de tegel (elke minuut) stelt zijn vier vragen tegelijk."""
    busy = peak = 0

    async def handler(req: httpx.Request):
        nonlocal busy, peak
        busy += 1
        peak = max(peak, busy)
        await asyncio.sleep(0.02)
        busy -= 1
        if req.url.path == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if req.url.path == "/api/v3/admin/workers/":
            return httpx.Response(200, json=[{"worker_id": "w1"}])
        return httpx.Response(200, json={"results": [], "pagination": {"count": 0}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert await Authentik("https://auth.example", {}, {"token": "t"}, c).health() == {"version": "2025.10.1"}
    assert peak > 1


async def test_check_fout_van_de_versie_eerst():
    def handler(req: httpx.Request):
        if req.url.path == "/api/v3/admin/version/":
            return httpx.Response(401, json={"detail": "Token invalid/expired"})
        if req.url.path == "/api/v3/admin/workers/":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(IntegrationError) as e:
            await Authentik("https://auth.example", {}, {"token": "t"}, c).health()
    assert "401" in str(e.value)
