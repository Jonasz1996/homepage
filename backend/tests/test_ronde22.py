"""Ronde 22: versies met een samenvatting, ClusterForge-nodetags, Homarr, woord hoofdlettergevoelig, blueprints."""
from app.layout import DIFF_MAX, layout_diff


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
