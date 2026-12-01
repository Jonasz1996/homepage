"""Ronde 23: onderhoud per tag, versies terugzetten met de wijzigingen, Glance, ClusterForge-omgeving, Authentik."""


async def _tiles(authed, *specs):
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    return [(await authed.post("/api/services", json={"group_id": gid, "name": n, "tags": t})).json()["id"]
            for n, t in specs]


async def test_onderhoud_per_tag(authed):
    a, b, c = await _tiles(authed, ("Plex", ["Media"]), ("Jelly", ["media", "film"]), ("NAS", ["opslag"]))
    r = await authed.post("/api/tags/%23media/maintenance", json={"minutes": 60})
    assert r.status_code == 200, r.text
    assert r.json()["services"] == 2
    until = {s: (await authed.get(f"/api/services/{s}")).json()["maintenance_until"] for s in (a, b, c)}
    assert until[a] and until[b] and until[c] is None
    assert (await authed.post("/api/tags/media/maintenance", json={"minutes": 0})).json()["maintenance_until"] is None
    assert (await authed.get(f"/api/services/{a}")).json()["maintenance_until"] is None
    assert (await authed.post("/api/tags/bestaatniet/maintenance", json={"minutes": 30})).status_code == 404
    audit = (await authed.get("/api/auth/audit")).json()
    assert any(e.get("action") == "maintenance" and "media" in str(e) for e in (audit.get("items") or audit))
