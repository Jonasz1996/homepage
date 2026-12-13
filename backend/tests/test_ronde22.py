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
    assert db1.tags == ["clusterforge", "databasecluster", "prod", "db", "mariadb"]
    db1_id = db1.id
    # Een tag weg in ClusterForge: ook weg op de tegel.
    fake.nodes[0]["tags"] = ["prod"]
    await cfs.sync(db, http)
    await db.commit()
    await db.refresh(await db.get(Service, db1_id))
    assert (await db.get(Service, db1_id)).tags == ["clusterforge", "databasecluster", "prod", "db"]
    await db.close()


HOMARR_CFG = {
    "schemaVersion": 2, "configProperties": {"name": "thuis"},
    "categories": [{"id": "c2", "name": "Infra", "position": 2}, {"id": "c1", "name": "Media", "position": 1}],
    "wrappers": [{"id": "default", "position": 0}],
    "apps": [
        {"id": "a1", "name": "Plex", "url": "http://192.168.40.50:32400", "behaviour": {"externalUrl": "https://plex.example"},
         "network": {"enabledStatusChecker": True, "statusCodes": ["200", "401"]},
         "appearance": {"iconUrl": "https://cdn.jsdelivr.net/gh/walkxcode/dashboard-icons/png/plex.png"},
         "area": {"type": "category", "properties": {"id": "c1"}}},
        {"id": "a2", "name": "PVE", "url": "https://pve.example:8006", "behaviour": {"externalUrl": ""},
         "network": {"enabledStatusChecker": False}, "appearance": {"iconUrl": "/icons/pve.png"},
         "area": {"type": "category", "properties": {"id": "c2"}}},
        {"id": "a3", "name": "Los", "url": "javascript:alert(1)", "area": {"type": "wrapper", "properties": {"id": "default"}},
         "appearance": {"iconUrl": "https://example.com/x.svg"}},
        {"id": "a4", "name": ""},
    ],
    "widgets": [],
}


def test_homarr_parse():
    from app.routers.importexport import _homarr_icon, is_homarr, parse_homarr

    assert is_homarr(HOMARR_CFG) and not is_homarr({"apps": []}) and not is_homarr([])
    assert _homarr_icon("https://cdn.jsdelivr.net/gh/walkxcode/dashboard-icons@main/svg/Home-Assistant.svg") == "home-assistant"
    assert _homarr_icon("/icons/x.png") is None and _homarr_icon("data:image/png;base64,AA") is None
    [(page, groups)] = parse_homarr(HOMARR_CFG)
    assert page == "thuis" and [g for g, _ in groups] == ["Homarr", "Media", "Infra"]
    by = {s["name"]: s for _, ss in groups for s in ss}
    assert by["Plex"]["url"] == "https://plex.example" and by["Plex"]["icon"] == "plex"
    assert by["Plex"]["check"] == {"type": "http", "target": "http://192.168.40.50:32400", "interval": 60, "accept": "401"}
    assert by["PVE"]["url"] == "https://pve.example:8006" and by["PVE"]["check"] == {} and by["PVE"]["icon"] is None
    assert by["Los"]["url"] is None and by["Los"]["icon"] == "https://example.com/x.svg"


async def test_homarr_import(authed):
    import json

    r = (await authed.post("/api/import/preview", json={"yaml": json.dumps(HOMARR_CFG)})).json()
    assert r["services"] == 3 and r["checks"] == 1
    assert (await authed.post("/api/import", json={"yaml": json.dumps(HOMARR_CFG)})).status_code == 200
    layout = (await authed.get("/api/layout")).json()
    page = next(p for p in layout["pages"] if p["name"] == "thuis")
    assert [g["name"] for g in page["groups"]] == ["Homarr", "Media", "Infra"]


def test_woord_hoofdlettergevoelig():
    from app.monitoring.checks import _content_error
    from app.routers.importexport import kuma_check
    from app.schemas import CheckIn

    body = b"<h1>Jellyfin</h1>"
    assert _content_error({"keyword": "jellyfin"}, body) is None
    assert _content_error({"keyword": "jellyfin", "keyword_case": True}, body) == "'jellyfin' niet gevonden"
    assert _content_error({"keyword": "Jellyfin", "keyword_case": True}, body) is None
    assert _content_error({"keyword": "JELLYFIN", "keyword_case": True, "keyword_absent": True}, body) is None
    assert CheckIn(type="http", target="http://x", keyword="a", keyword_case=True).keyword_case is True
    assert CheckIn(type="http", target="http://x", keyword_case=True).keyword_case is None
    assert CheckIn(type="tcp", target="x:1", keyword_case=True).keyword_case is None
    c = kuma_check({"type": "keyword", "url": "http://x", "keyword": "OK"})
    assert c["keyword"] == "OK" and c["keyword_case"] is True


async def test_authentik_blueprints():
    import httpx

    from app.integrations.authentik import Authentik

    bps = [{"name": "Mijn flow", "path": "custom/flow.yaml", "status": "error", "enabled": True,
            "last_applied": "2026-12-01T03:00:00+00:00"},
           {"name": "Uit", "status": "error", "enabled": False},
           {"name": "Goed", "status": "successful", "enabled": True}]

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/managed/blueprints/":
            return httpx.Response(200, json={"results": bps})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"detail": "Not found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert (info["blueprints met fout"]["value"], info["blueprints met fout"]["level"]) == (1, "warn")
    table = next(s for s in d["sections"] if s["title"] == "blueprints met een fout")
    assert [r[0]["v"] for r in table["rows"]] == ["Mijn flow"] and table["rows"][0][1]["v"] == "custom/flow.yaml"
    bps[:] = [bps[2]]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert info["blueprints met fout"]["level"] == "ok"
    assert not any(s["title"] == "blueprints met een fout" for s in d["sections"])


async def test_import_zonder_clusterforge_merken(authed):
    from app.routers.importexport import import_config

    assert import_config({"cf_beheer": "node:1", "cf_tags": ["x"], "cf_key": "a", "cf_api": 3, "managed_by": "cf",
                          "zabbix": {"host": "db1"}, "cluster": "db"}) == {"zabbix": {"host": "db1"}, "cluster": "db"}
    assert import_config(["x"]) == {} and import_config(None) == {}
    yml = ("version: 1\npages:\n- name: T\n  groups:\n  - name: G\n    services:\n    - name: db1\n"
           "      type: clusterforge\n      config: {cf_beheer: 'node:1', node: n1, zabbix: z}\n"
           "    - name: Raar\n      config: [1, 2]\n")
    assert (await authed.post("/api/import", json={"yaml": yml})).status_code == 200
    layout = (await authed.get("/api/layout")).json()
    by = {s["name"]: s for p in layout["pages"] for g in p["groups"] for s in g["services"]}
    assert by["db1"]["config"] == {"node": "n1", "zabbix": "z"} and by["Raar"]["config"] == {}
