"""Ronde 12 nr. 7: de gezondheid van de outposts tegelijk opvragen, met een grens, in de volgorde van de lijst."""
import asyncio

import httpx

from app.integrations import authentik
from app.integrations.authentik import Authentik


async def test_tegelijk_met_grens(monkeypatch):
    monkeypatch.setattr(authentik, "OUTPOST_PARALLEL", 3)
    busy = peak = 0

    async def handler(req: httpx.Request):
        nonlocal busy, peak
        p = req.url.path
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": [{"pk": str(i), "name": f"o{i}"} for i in range(10)]})
        busy += 1
        peak = max(peak, busy)
        await asyncio.sleep(0.02)
        busy -= 1
        pk = p.split("/")[-3]
        if pk == "4":
            return httpx.Response(500, json={"detail": "stuk"})
        return httpx.Response(200, json=[{"last_seen": "2026-12-01T00:00:00Z", "version": pk}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        out = await Authentik("https://auth.example", {}, {"token": "t"}, c).outposts()
    assert [o["name"] for o, _ in out] == [f"o{i}" for i in range(10)]
    assert [h[0]["version"] if h else None for _, h in out] == ["0", "1", "2", "3", None, "5", "6", "7", "8", "9"]
    assert 1 < peak <= 3
