"""Plugin Iconen raden (Jonas, 2026-12-07)."""

from app import icoonraden
from app.clusterforge_sync import _desired
from app.models import Service

from .test_capacity import _db
from .test_integrations import _group, _svc


def test_raden():
    assert icoonraden.guess("plex-01") == "plex.png"
    assert icoonraden.guess("https://home-assistant.jbogaert.be/") == "home-assistant.png"
    assert icoonraden.guess("pve2.jbogaert.be") == "proxmox.png"
    assert icoonraden.guess("iets-onbekends") is None
    assert icoonraden.guess(None, "", "postgresql") == "postgres.png"


class _CF:
    def link(self, url):
        return url


def test_clustertegel_krijgt_het_icoon_van_zijn_type():
    clusters = [{"id": 1, "slug": "db", "name": "Database", "type": "postgresql"}, {"id": 2, "slug": "x", "name": "X"}]
    _, tiles = _desired(_CF(), clusters, [], raden=True)
    assert tiles["cluster:1"]["icon"] == "postgres.png" and tiles["cluster:2"]["icon"] == "mdi-server-network"
    _, tiles = _desired(_CF(), clusters, [], raden=False)
    assert tiles["cluster:1"]["icon"] == "mdi-server-network"


async def test_tegels_zonder_icoon(authed):
    g = await _group(authed)
    plex = await _svc(authed, g, "", "https://plex.jbogaert.be", name="Plex")
    vreemd = await _svc(authed, g, "", "https://iets.jbogaert.be", name="Iets")
    agen, db = await _db()
    try:
        for sid in (plex, vreemd):
            (await db.get(Service, sid)).icon = None
        await db.commit()
    finally:
        await agen.aclose()
    r = await authed.get("/api/opruimen/iconen")
    assert r.status_code == 200 and r.json()["items"] == [{"id": plex, "name": "Plex", "icon": "plex.png"}]
    r = await authed.post("/api/opruimen/iconen")
    assert r.json() == {"changed": 1, "names": ["Plex"]}
    assert (await authed.get("/api/opruimen/iconen")).json()["items"] == []
    revs = (await authed.get("/api/revisions")).json()
    assert any("iconen geraden" in (x.get("summary") or "") for x in (revs if isinstance(revs, list) else revs.get("items", [])))
    assert (await authed.put("/api/plugins/autoicoon", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/opruimen/iconen")).status_code == 404
