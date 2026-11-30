"""Ronde 8 nr. 3: een check nu testen vanuit het formulier, zonder op te slaan."""

import asyncio

from sqlalchemy import func, select

from app.models import CheckResult

from .test_capacity import _db


async def test_proef(authed):
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        r = await authed.post("/api/checks/proef", json={"check": {"type": "tcp", "target": f"127.0.0.1:{port}"}})
        assert r.status_code == 200, r.text
        assert r.json()["ok"] is True and r.json()["latency_ms"] is not None
        # Zonder doel: uit de URL van het formulier.
        r = await authed.post("/api/checks/proef", json={"check": {"type": "tcp"}, "url": f"http://127.0.0.1:{port}"})
        assert r.json()["ok"] is True
    r = await authed.post("/api/checks/proef", json={"check": {"type": "tcp", "target": "127.0.0.1:1"}})
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["error"]
    # Niets bewaard.
    agen, db = await _db()
    assert (await db.execute(select(func.count()).select_from(CheckResult))).scalar_one() == 0
    await agen.aclose()


async def test_proef_fouten(authed):
    r = await authed.post("/api/checks/proef", json={"check": {"type": "tcp", "target": "geen-poort"}})
    assert r.status_code == 422 and "host:poort" in r.json()["detail"]
    assert (await authed.post("/api/checks/proef", json={"check": {}})).status_code == 422
    r = await authed.post("/api/checks/proef", json={"check": {"type": "push", "interval": 300}})
    assert r.status_code == 400


async def test_proef_hoogstens_20_per_minuut(authed, monkeypatch):
    """Ronde 9 nr. 5: nu testen is geen poortscanner."""
    from app.routers import monitoring

    monkeypatch.setattr(monitoring, "_proef_calls", {})
    assert [monitoring.proef_wait(1, now=100.0 + i) for i in range(20)] == [0] * 20
    assert monitoring.proef_wait(1, now=120.0) == 40
    assert monitoring.proef_wait(2, now=120.0) == 0  # een andere gebruiker telt apart
    assert monitoring.proef_wait(1, now=160.5) == 0  # de eerste is uit het venster

    monkeypatch.setattr(monitoring, "PROEF_MAX", 2)
    monkeypatch.setattr(monitoring, "_proef_calls", {})
    body = {"check": {"type": "tcp", "target": "127.0.0.1:1"}}
    assert (await authed.post("/api/checks/proef", json=body)).status_code == 200
    assert (await authed.post("/api/checks/proef", json=body)).status_code == 200
    r = await authed.post("/api/checks/proef", json=body)
    assert r.status_code == 429 and "hoogstens 2 keer" in r.json()["detail"] and int(r.headers["retry-after"]) >= 1
