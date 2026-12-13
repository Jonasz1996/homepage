"""Ronde 23: onderhoud per tag, versies terugzetten met de wijzigingen, Glance, ClusterForge-omgeving, Authentik."""
from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)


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


async def test_terugzetten_toont_wat_verandert(authed):
    a, b = await _tiles(authed, ("Plex", ["media"]), ("NAS", []))
    revs = (await authed.get("/api/revisions")).json()
    plex_only = revs[1]["id"]  # de versie na Plex, voor NAS
    await authed.patch(f"/api/services/{a}", json={"group_id": (await authed.get(f"/api/services/{a}")).json()["group_id"],
                                                   "name": "Plex 2"})
    d = (await authed.get(f"/api/revisions/{plex_only}/diff?tegen=nu")).json()
    assert d["changes"] == ["tegel NAS weg uit G", "tegel Plex 2 heet nu Plex"]
    cur = (await authed.get("/api/revisions")).json()[0]["id"]
    assert (await authed.get(f"/api/revisions/{cur}/diff?tegen=nu")).json()["changes"] == []
    assert (await authed.get(f"/api/revisions/{cur}/diff?tegen=x")).status_code == 422


GLANCE = """
server:
  port: 8080
pages:
  - name: Home
    columns:
      - size: small
        widgets:
          - type: calendar
          - type: bookmarks
            groups:
              - title: Werk
                links:
                  - title: Mail
                    url: https://mail.example
                    icon: si:gmail
              - links:
                  - title: Kaal
                    url: https://kaal.example
      - size: full
        widgets:
          - type: group
            widgets:
              - type: monitor
                title: Diensten
                sites:
                  - title: Jellyfin
                    url: https://jelly.example
                    check-url: http://192.168.40.5:8096
                    icon: di:jellyfin
                    allow-insecure: true
                    alt-status-codes: [403]
                  - title: Raar
                    url: javascript:alert(1)
                    icon: auto-invert mdi:server
  - name: Leeg
    columns: []
"""


def test_glance_parse():
    import yaml

    from app.routers.importexport import _glance_icon, is_glance, parse_glance

    data = yaml.safe_load(GLANCE)
    assert is_glance(data) and not is_glance({"pages": [{"name": "x", "groups": []}]})
    assert _glance_icon("sh:proxmox") == "sh-proxmox" and _glance_icon("/assets/x.png") is None
    [(page, groups)] = parse_glance(data)
    assert page == "Home" and [g for g, _ in groups] == ["Werk", "Bladwijzers", "Diensten"]
    by = {s["name"]: s for _, ss in groups for s in ss}
    assert by["Mail"]["icon"] == "si-gmail" and by["Mail"]["check"] == {}
    assert by["Jellyfin"]["icon"] == "jellyfin"
    assert by["Jellyfin"]["check"] == {"type": "http", "target": "http://192.168.40.5:8096", "interval": 60,
                                       "insecure": True, "accept": "403"}
    assert by["Raar"]["url"] is None and by["Raar"]["check"] == {} and by["Raar"]["icon"] == "mdi-server"


async def test_glance_import(authed):
    r = (await authed.post("/api/import/preview", json={"yaml": GLANCE})).json()
    assert r["services"] == 4 and r["checks"] == 1
    assert (await authed.post("/api/import", json={"yaml": GLANCE})).status_code == 200
    layout = (await authed.get("/api/layout")).json()
    page = next(p for p in layout["pages"] if p["name"] == "Home")
    assert [g["name"] for g in page["groups"]] == ["Werk", "Bladwijzers", "Diensten"]


def test_clusterforge_omgeving_als_tag():
    from app.clusterforge_sync import cf_tags

    assert cf_tags("db", "prod") == ["clusterforge", "db", "prod"]
    assert cf_tags("db", "") == ["clusterforge", "db"] and cf_tags(None) == ["clusterforge"]
    assert cf_tags("db", "<x>") == ["clusterforge", "db"]


async def test_authentik_providers_zonder_app():
    import httpx

    from app.integrations.authentik import Authentik

    provs = [{"name": "Grafana", "verbose_name": "OAuth2/OpenID Provider", "assigned_application_name": "Grafana"},
             {"name": "oud-proxy", "verbose_name": "Proxy Provider", "assigned_application_name": ""},
             {"name": "scim", "verbose_name": "SCIM Provider", "assigned_application_name": None,
              "assigned_backchannel_application_name": "Grafana"}]

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/providers/all/":
            return httpx.Response(200, json={"results": provs})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"detail": "Not found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert (info["providers zonder app"]["value"], info["providers zonder app"]["level"]) == (1, "warn")
    table = next(s for s in d["sections"] if s["title"] == "providers zonder applicatie")
    assert [[c["v"] for c in r] for r in table["rows"]] == [["oud-proxy", "Proxy Provider"]]


async def test_onderhoud_tag_met_spatie(authed):
    (a,) = await _tiles(authed, ("Emby", ["Media server"]))
    assert (await authed.post("/api/tags/media_server/maintenance", json={"minutes": 30})).json()["services"] == 1
    assert (await authed.post("/api/tags/Media%20server/maintenance", json={"minutes": 0})).json()["services"] == 1


async def test_clusterforge_sync_zonder_wijziging_schrijft_niets(authed, cfn):  # noqa: F811 (fixture)
    """Ronde 23 nr. 8: elke 5 minuten een sync; zonder wijziging in ClusterForge geen UPDATE op de tegels."""
    from sqlalchemy import event

    from app import clusterforge_sync as cfs

    from .test_clusterforge import _api, _tile
    from .test_integrations import _group
    from .test_meldingen_onderhoud import _db

    fake, http = cfn
    fake.nodes[0]["tags"] = ["prod", "mariadb"]
    src = await _tile(authed, await _group(authed), await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).status_code == 200
    _agen, db = await _db()
    seen: list[str] = []

    def count(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith(("UPDATE SERVICES", "INSERT INTO SERVICES", "DELETE FROM SERVICES",
                                                  "INSERT INTO REVISIONS")):
            seen.append(statement.split("\n")[0][:80])

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        for _ in range(2):
            r = await cfs.sync(db, http)
            await db.commit()
            assert (r["added"], r["changed"], r["removed"]) == (0, 0, 0)
        assert seen == []
        # De teller zelf werkt: een hernoemde node is wel een UPDATE (en een versie).
        fake.nodes[0]["hostname"] = "db1-nieuw"
        assert (await cfs.sync(db, http))["changed"] == 1
        await db.commit()
        assert any(x.upper().startswith("UPDATE SERVICES") for x in seen)
    finally:
        event.remove(engine, "before_cursor_execute", count)
        await db.close()
