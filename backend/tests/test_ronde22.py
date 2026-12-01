"""Ronde 22: versies met een samenvatting, ClusterForge-nodetags, Homarr, woord hoofdlettergevoelig, blueprints."""
from app.layout import DIFF_MAX, layout_diff

from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)


def _snap(services, group="Media", gid=1, page="Thuis"):
    return {"pages": [{"id": 1, "name": page, "groups": [{"id": gid, "name": group, "services": services}]}]}


def test_layout_diff():
    a = _snap([{"id": 1, "name": "Plex", "url": "http://a", "check": {"type": "http", "target": "http://a"},
                "tags": ["media"]},
               {"id": 2, "name": "NAS"}])
    b = _snap([{"id": 1, "name": "Plex 2", "url": "http://b", "check": {"type": "http", "target": "http://a",
                                                                        "paused": True},
                "tags": ["film"]},
               {"id": 3, "name": "Jelly"}], group="Films", page="Thuis")
    assert layout_diff(a, b) == [
        "groep Media heet nu Films", "tegel Jelly erbij in Films", "tegel NAS weg uit Media",
        "tegel Plex heet nu Plex 2", "Plex 2: URL http://b", "Plex 2: check http http://a (gepauzeerd)",
        "Plex 2: tags +film -media"]
    moved = {"pages": [{"id": 1, "name": "Thuis", "groups": [
        {"id": 1, "name": "Media", "services": []}, {"id": 2, "name": "Infra", "services": [{"id": 2, "name": "NAS"}]}]}]}
    assert layout_diff(_snap([{"id": 2, "name": "NAS"}]), moved) == ["groep Infra erbij", "NAS verplaatst van Media naar Infra"]
    assert layout_diff(a, a) == []
    assert layout_diff(None, _snap([]))[0] == "pagina Thuis erbij"
    many = layout_diff(None, _snap([{"id": i, "name": f"t{i}"} for i in range(100)]))
    assert len(many) == DIFF_MAX + 1 and many[-1].startswith("... en nog")


async def test_versie_samenvatting(authed):
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    sid = (await authed.post("/api/services", json={"group_id": gid, "name": "Plex"})).json()["id"]
    await authed.patch(f"/api/services/{sid}", json={"group_id": gid, "name": "Plex", "tags": ["media"]})
    revs = (await authed.get("/api/revisions")).json()
    d = (await authed.get(f"/api/revisions/{revs[0]['id']}/diff")).json()
    assert d["previous"] == revs[1]["id"] and d["changes"] == ["Plex: tags +media"]
    d = (await authed.get(f"/api/revisions/{revs[1]['id']}/diff")).json()
    assert d["changes"] == ["tegel Plex erbij in G"]
    assert (await authed.get("/api/revisions/999999/diff")).status_code == 404


async def test_clusterforge_nodetags(authed, cfn):  # noqa: F811 (fixture)
    from app import clusterforge_sync as cfs
    from app.models import Service

    from .test_clusterforge import _api, _tile
    from .test_clusterforge_beheer import _state
    from .test_integrations import _group
    from .test_meldingen_onderhoud import _db

    assert cfs.node_tags({"tags": ["prod", "<x>", 3, "Prod"]}) == ["prod"] and cfs.node_tags({"tags": "x"}) == []
    fake, http = cfn
    fake.nodes[0]["tags"] = ["prod", "mariadb"]
    src = await _tile(authed, await _group(authed), await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).status_code == 200
    _agen, db = await _db()
    _, tiles = await _state(db)
    db1 = next(t for t in tiles if t.name == "db1")
    assert db1.tags == ["clusterforge", "databasecluster", "prod", "mariadb"]
    db1_id = db1.id
    # Een tag weg in ClusterForge: ook weg op de tegel.
    fake.nodes[0]["tags"] = ["prod"]
    await cfs.sync(db, http)
    await db.commit()
    await db.refresh(await db.get(Service, db1_id))
    assert (await db.get(Service, db1_id)).tags == ["clusterforge", "databasecluster", "prod"]
    await db.close()
