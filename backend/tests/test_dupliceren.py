"""Ronde 10 nr. 2: een tegel dupliceren."""
from sqlalchemy import select

from app.db import get_db
from app.main import app
from app.models import PushMonitor


async def _db():
    agen = app.dependency_overrides[get_db]()
    return await agen.__anext__()


async def _group(authed):
    page = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    return (await authed.post("/api/groups", json={"page_id": page, "name": "G"})).json()["id"]


async def test_kopie_met_zelfde_check_zonder_push(authed):
    group = await _group(authed)
    sid = (await authed.post("/api/services", json={
        "group_id": group, "name": "Jellyfin", "url": "https://jelly.jbogaert.be", "icon": "jellyfin",
        "description": "films", "check": {"type": "http", "interval": 120, "keyword": "Jellyfin"},
    })).json()["id"]
    assert (await authed.post(f"/api/services/{sid}/push")).status_code in (200, 201)
    r = await authed.post(f"/api/services/{sid}/duplicate")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Jellyfin (kopie)" and body["id"] != sid
    copy = (await authed.get(f"/api/services/{body['id']}")).json()
    assert copy["url"] == "https://jelly.jbogaert.be" and copy["icon"] == "jellyfin"
    assert copy["check"]["keyword"] == "Jellyfin" and copy["check"]["interval"] == 120
    db = await _db()
    mons = (await db.execute(select(PushMonitor.service_id))).scalars().all()
    assert body["id"] not in mons
    layout = (await authed.get("/api/layout")).json()
    names = [s["name"] for p in layout["pages"] for g in p["groups"] for s in g["services"]]
    assert names == ["Jellyfin", "Jellyfin (kopie)"]


async def test_kopie_is_niet_van_clusterforge(authed):
    group = await _group(authed)
    r = await authed.post("/api/services", json={
        "group_id": group, "name": "x" * 80, "url": "https://x.jbogaert.be",
        "config": {"managed_by": "clusterforge", "cf_key": "app:1", "cf_api": 3, "app": "jellyfin", "kleur": "rood"}})
    assert r.status_code == 201, r.text
    r = await authed.post(f"/api/services/{r.json()['id']}/duplicate")
    assert r.status_code == 201, r.text
    copy = (await authed.get(f"/api/services/{r.json()['id']}")).json()
    assert copy["config"] == {"kleur": "rood"}
    assert len(copy["name"]) <= 80 and copy["name"].endswith(" (kopie)")


async def test_onbekende_tegel(authed):
    assert (await authed.post("/api/services/99999/duplicate")).status_code == 404
