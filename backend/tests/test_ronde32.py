"""Ronde 32: meer over de nodes (worker, vergeten, auditlog per node), het auditlog bewaren, Authentik."""

from datetime import datetime, timedelta, timezone

from app import nodesleutel
from app.health import selfcheck
from app.models import AppState

from .test_buitenaf import _db


async def test_worker_meldt_zich_per_node(authed):
    """Nr. 1: elke heartbeat zet de worker van deze node in worker_nodes; Gezondheid toont het bij de node."""
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        now = datetime.now(timezone.utc)
        st = AppState(key=nodesleutel.WORKER_KEY, value={"weg": (now - timedelta(days=30)).isoformat()})
        db.add(st)
        await db.flush()
        await selfcheck.heartbeat(db, now)
        await db.commit()
        beats = (await db.get(AppState, nodesleutel.WORKER_KEY)).value
        assert set(beats) == {nodesleutel.node_name()}  # een node die al 30 dagen niets meldde, is weg
    finally:
        await agen.aclose()
    me = [n for n in (await authed.get("/api/health")).json()["nodes"]["nodes"] if n["deze"]][0]
    assert me["worker"]


async def test_auditlog_onthoudt_de_node(authed):
    """Nr. 2: elke regel krijgt de node die het verzoek afhandelde, in de API en in de CSV."""
    await authed.get("/api/auth/audit.csv")  # schrijft zelf een regel export_auditlog
    r = (await authed.get("/api/auth/audit", params={"action": "export_auditlog"})).json()["items"]
    assert r and r[0]["node"] == nodesleutel.node_name()
    lines = (await authed.get("/api/auth/audit.csv", params={"action": "export_auditlog"})).text.splitlines()
    assert lines[0] == "tijd,wie,wat,ip,details,node" and lines[1].endswith("," + nodesleutel.node_name())
