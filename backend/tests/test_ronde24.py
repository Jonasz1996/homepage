"""Ronde 24: tags hernoemen en weghalen, export per tag, Homer, Authentik, ClusterForge-rol, foute tags."""
from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)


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


HOMER_YML = """
title: "Thuis"
subtitle: "Homer"
services:
  - name: "Media"
    icon: "fas fa-film"
    items:
      - name: "Plex"
        logo: "https://cdn.example/plex.png"
        subtitle: "films"
        tag: "media"
        url: "https://plex.example"
        type: "Ping"
      - name: "Jelly"
        logo: "assets/tools/jelly.png"
        icon: "fas fa-play"
        url: "https://jelly.example"
        type: "Ping"
        endpoint: "http://10.0.0.5:8096/health"
      - subtitle: "zonder naam"
  - name: "Leeg"
    items: []
  - name: "Links"
    items:
      - name: "Wiki"
        url: "https://wiki.example"
"""


def test_homer_parse():
    from app.routers.importexport import _parse_import
    pages = _parse_import(HOMER_YML)
    assert [(p, [g for g, _ in gs]) for p, gs in pages] == [("Thuis", ["Media", "Links"])]
    plex, jelly = pages[0][1][0][1]
    assert plex["icon"] == "https://cdn.example/plex.png" and plex["description"] == "films"
    assert plex["tags"] == ["media"]
    assert plex["check"] == {"type": "http", "target": "https://plex.example", "interval": 60}
    assert jelly["icon"] is None and jelly["check"]["target"] == "http://10.0.0.5:8096/health"
    assert pages[0][1][1][1][0]["check"] == {}


async def test_homer_import(authed):
    r = await authed.post("/api/import/preview", json={"yaml": HOMER_YML})
    assert r.status_code == 200, r.text
    r = await authed.post("/api/import", json={"yaml": HOMER_YML})
    assert r.status_code == 200, r.text
    lay = (await authed.get("/api/layout")).json()
    names = {s["name"] for p in lay["pages"] for g in p["groups"] for s in g["services"]}
    assert {"Plex", "Jelly", "Wiki"} <= names


async def test_authentik_open_apps():
    import httpx

    from app.integrations.authentik import Authentik

    apps = [{"pk": "a1", "name": "Grafana", "slug": "grafana", "provider": 1,
             "provider_obj": {"name": "grafana-oidc", "verbose_name": "OAuth2/OpenID Provider"}},
            {"pk": "a2", "name": "Wiki", "slug": "wiki", "provider": 2,
             "provider_obj": {"name": "wiki-proxy", "verbose_name": "Proxy Provider"}},
            {"pk": "a3", "name": "Link", "slug": "link", "provider": None, "provider_obj": None},
            {"pk": "a4", "name": "Oud", "slug": "oud", "provider": 4, "provider_obj": {"name": "p4"}}]
    binds = [{"target": "a1", "enabled": True}, {"target": "a4", "enabled": False}]
    allowed = {"bindings": True}

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/core/applications/":
            return httpx.Response(200, json={"results": apps})
        if p == "/api/v3/policies/bindings/":
            if not allowed["bindings"]:
                return httpx.Response(403, json={"detail": "nope"})
            return httpx.Response(200, json={"results": binds})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"detail": "Not found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
        info = {f["label"]: f for f in d["sections"][0]["items"]}
        # Wiki en Oud (binding uit) staan open; Link heeft geen provider en telt niet.
        assert (info["open voor iedereen"]["value"], info["open voor iedereen"]["level"]) == (2, "warn")
        table = next(s for s in d["sections"] if s["title"].startswith("apps zonder beleid"))
        assert [r[0]["v"] for r in table["rows"]] == ["Wiki", "Oud"]
        allowed["bindings"] = False  # zonder view_policybinding: het veld valt weg, de rest blijft
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
        assert "open voor iedereen" not in {f["label"] for f in d["sections"][0]["items"]}


async def test_clusterforge_rol_als_tag(authed, cfn):  # noqa: F811 (fixture)
    from app import clusterforge_sync as cfs
    from app.models import Service

    from .test_clusterforge import _api, _tile
    from .test_clusterforge_beheer import _state
    from .test_integrations import _group
    from .test_meldingen_onderhoud import _db

    fake, http = cfn
    fake.nodes[0]["role"] = "primary"
    src = await _tile(authed, await _group(authed), await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).status_code == 200
    _agen, db = await _db()
    _, tiles = await _state(db)
    db1 = next(t for t in tiles if t.name == "db1")
    assert "primary" in db1.tags
    db1_id = db1.id
    # Failover: de rol wisselt, de oude tag gaat weg (eigen tags blijven).
    db1.tags = [*db1.tags, "kelder"]
    await db.commit()
    fake.nodes[0]["role"] = "replica"
    await cfs.sync(db, http)
    await db.commit()
    await db.refresh(await db.get(Service, db1_id))
    tags = (await db.get(Service, db1_id)).tags
    assert "replica" in tags and "primary" not in tags and "kelder" in tags
    fake.nodes[0]["role"] = "<raar>"  # geen geldige tag: valt weg
    await cfs.sync(db, http)
    await db.commit()
    await db.refresh(await db.get(Service, db1_id))
    assert "replica" not in (await db.get(Service, db1_id)).tags
    await db.close()


async def test_foute_tag_en_kijker(authed):
    """Ronde 24 nr. 7: een tag die geen tag kan zijn geeft 422; een kijker kan geen onderhoud, hernoemen of export."""
    from .test_alleen_lezen import _kijker

    await _tiles(authed, ("Plex", ["media"]))
    long = "x" * 33
    for path, body in ((f"/api/tags/{long}/maintenance", {"minutes": 30}), ("/api/tags/%3Cscript%3E/rename", {"naar": ""}),
                       (f"/api/tags/{long}/rename", {"naar": "y"})):
        r = await authed.post(path, json=body)
        assert r.status_code == 422, (path, r.text)
    assert (await authed.get("/api/export?tag=%3Cx%3E")).status_code == 422
    assert (await authed.get("/api/export?tag=" + "x" * 41)).status_code == 422
    c, _info = await _kijker(authed)
    try:
        assert (await c.post("/api/tags/media/maintenance", json={"minutes": 30})).status_code == 403
        assert (await c.post("/api/tags/media/rename", json={"naar": ""})).status_code == 403
        assert (await c.get("/api/export?tag=media")).status_code == 403
    finally:
        await c.aclose()
    assert await _tags(authed, (await authed.get("/api/layout")).json()["pages"][0]["groups"][0]["services"][0]["id"]) == ["media"]
