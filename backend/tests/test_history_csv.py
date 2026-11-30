"""Ronde 11 nr. 4: de geschiedenis van een tegel als CSV."""
from datetime import datetime, timedelta, timezone

from app.db import get_db
from app.main import app
from app.models import CheckResult
from app.routers.monitoring import csv_cell


def test_cellen():
    assert csv_cell(None) == "" and csv_cell(12.5) == "12.5"
    assert csv_cell('a,"b"') == '"a,""b"""'
    assert csv_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert csv_cell("-1") == "'-1"


async def test_csv(authed):
    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    group = (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]
    sid = (await authed.post("/api/services", json={"group_id": group, "name": "NAS / opslag",
                                                    "check": {"type": "ping", "target": "10.0.0.1"}})).json()["id"]
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    now = datetime.now(timezone.utc)
    db.add_all([CheckResult(service_id=sid, ts=now - timedelta(minutes=3), ok=True, latency_ms=1.234),
                CheckResult(service_id=sid, ts=now - timedelta(minutes=2), ok=False, error="=kapot, echt"),
                CheckResult(service_id=sid, ts=now - timedelta(days=3), ok=True, latency_ms=2.0)])
    await db.commit()
    r = await authed.get(f"/api/services/{sid}/history.csv?range=24h")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="NAS-opslag-24h.csv"' in r.headers["content-disposition"]
    lines = r.text.split("\r\n")
    assert lines[0] == "tijd,status,ms,http,onderhoud,fout"
    assert lines[1].endswith(",up,1.2,,,") and lines[2].endswith(",down,,,,\"'=kapot, echt\"")
    assert lines[3] == "" and len(lines) == 4
    assert len((await authed.get(f"/api/services/{sid}/history.csv?range=7d")).text.split("\r\n")) == 5
    assert (await authed.get(f"/api/services/{sid}/history.csv?range=1y")).status_code == 422
    assert (await authed.get("/api/services/9999/history.csv")).status_code == 404
