"""Ronde 24: tags hernoemen en weghalen, export per tag, Homer, Authentik, ClusterForge-rol, foute tags."""


async def _tiles(authed, *specs):
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    return [(await authed.post("/api/services", json={"group_id": gid, "name": n, "tags": t})).json()["id"]
            for n, t in specs]


async def _tags(authed, sid):
    return (await authed.get(f"/api/services/{sid}")).json()["tags"]


async def test_tag_hernoemen_en_weghalen(authed):
    a, b, c = await _tiles(authed, ("Plex", ["Media", "kelder"]), ("Jelly", ["film", "media"]), ("NAS", ["opslag"]))
    r = await authed.post("/api/tags/media/rename", json={"naar": "Media server"})
    assert r.status_code == 200, r.text
    assert r.json() == {"services": 2, "overgeslagen": 0, "naar": "Media server"}
    assert await _tags(authed, a) == ["Media server", "kelder"]  # op dezelfde plaats
    assert await _tags(authed, b) == ["film", "Media server"]
    assert await _tags(authed, c) == ["opslag"]
    # Hernoemen naar een tag die de tegel al heeft: geen dubbel.
    assert (await authed.post("/api/tags/film/rename", json={"naar": "media_server"})).json()["services"] == 1
    assert await _tags(authed, b) == ["media_server"]  # dezelfde tag in het zoekveld: één
    # Weghalen (naar leeg), met de spatie-schrijfwijze uit het zoekveld.
    assert (await authed.post("/api/tags/%23media_server/rename", json={"naar": ""})).json()["services"] == 2
    assert await _tags(authed, a) == ["kelder"] and await _tags(authed, b) == []
    assert (await authed.post("/api/tags/media_server/rename", json={"naar": ""})).status_code == 404
    revs = (await authed.get("/api/revisions")).json()
    assert any("weggehaald" in str(x) for x in (revs if isinstance(revs, list) else revs.get("items") or revs))
    audit = (await authed.get("/api/auth/audit")).json()
    assert any(e.get("action") == "tag_renamed" for e in (audit if isinstance(audit, list) else audit.get("items") or audit))


async def test_tag_hernoemen_foute_naam(authed):
    await _tiles(authed, ("Plex", ["media"]))
    assert (await authed.post("/api/tags/media/rename", json={"naar": "<script>"})).status_code == 422
    assert (await authed.post("/api/tags/media/rename", json={"naar": "x" * 41})).status_code == 422


async def test_export_per_tag(authed):
    import yaml
    await _tiles(authed, ("Plex", ["Media"]), ("Jelly", ["media server"]), ("NAS", ["opslag"]))
    r = await authed.get("/api/export?tag=%23media")
    assert r.status_code == 200, r.text
    assert "homepage-export-media" in r.headers["content-disposition"]
    doc = yaml.safe_load(r.text)
    names = [s["name"] for p in doc["pages"] for g in p["groups"] for s in g["services"]]
    assert names == ["Plex"]
    doc = yaml.safe_load((await authed.get("/api/export?tag=media_server&format=homepage")).text)
    assert [list(s) for g in doc for v in g.values() for s in v] == [["Jelly"]]
    assert (await authed.get("/api/export?tag=bestaatniet")).status_code == 404
    # De rest blijft gewoon in de volledige export.
    full = yaml.safe_load((await authed.get("/api/export")).text)
    assert len([s for p in full["pages"] for g in p["groups"] for s in g["services"]]) == 3
    audit = (await authed.get("/api/auth/audit")).json()
    audit = audit if isinstance(audit, list) else audit.get("items") or audit
    assert any(e.get("action") == "export" and "media" in str(e) for e in audit)
