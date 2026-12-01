"""Ronde 25: bookmarks.yaml van homepage.dev, Dashy-export, Authentik-tokens, statuspagina, ClusterForge-tags."""
from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)

BOOKMARKS = """
- Developer:
    - Github:
        - abbr: GH
          href: https://github.com/
          icon: github.png
          description: code
    - Kwaad:
        - abbr: JS
          href: javascript:alert(1)
- Social:
    - Reddit:
        - icon: reddit.png
          href: https://reddit.com/
    - Sub:
        - Dieper:
            - href: https://diep.example
"""


def test_homepage_bookmarks_parse():
    from app.routers.importexport import _parse_import
    pages = _parse_import(BOOKMARKS)
    groups = dict(pages[0][1])
    assert list(groups) == ["Developer", "Social", "Social / Sub"]
    gh, kwaad = groups["Developer"]
    assert (gh["name"], gh["url"], gh["icon"], gh["description"], gh["check"]) == (
        "Github", "https://github.com/", "github.png", "code", {})
    assert kwaad["url"] is None  # geen javascript:
    assert groups["Social / Sub"][0]["url"] == "https://diep.example"


def test_services_yaml_blijft_werken():
    from app.routers.importexport import _parse_import
    pages = _parse_import("- Media:\n    - Plex:\n        href: https://plex\n        siteMonitor: https://plex\n")
    plex = pages[0][1][0][1][0]
    assert plex["name"] == "Plex" and plex["check"]["type"] == "http"


async def test_homepage_bookmarks_import(authed):
    r = await authed.post("/api/import", json={"yaml": BOOKMARKS})
    assert r.status_code == 200, r.text
    lay = (await authed.get("/api/layout")).json()
    names = {s["name"]: s for p in lay["pages"] for g in p["groups"] for s in g["services"]}
    assert names["Github"]["url"] == "https://github.com/" and names["Kwaad"]["url"] is None


async def test_export_dashy(authed):
    import yaml
    pid = (await authed.post("/api/pages", json={"name": "Thuis"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "Media"})).json()["id"]
    r = await authed.post("/api/services", json={
        "group_id": gid, "name": "Plex", "url": "https://plex.example", "icon": "plex.svg", "description": "films",
        "notes": "geheime notitie", "tags": ["media"],
        "check": {"type": "http", "target": "http://10.0.0.5:32400/web", "insecure": True,
                  "headers": {"X-Plex-Client": "geheimclient"}}})
    assert r.status_code == 201, r.text
    await authed.post("/api/services", json={"group_id": gid, "name": "Wiki", "url": "https://wiki", "icon": "mdi-book"})
    r = await authed.get("/api/export?format=dashy")
    assert r.status_code == 200 and 'filename="conf.yml"' in r.headers["content-disposition"]
    assert "geheim" not in r.text and "X-Plex" not in r.text
    doc = yaml.safe_load(r.text)
    sec = next(s for s in doc["sections"] if s["name"].endswith("Media"))
    plex, wiki = sec["items"]
    assert plex == {"title": "Plex", "description": "films", "icon": "hl-plex", "url": "https://plex.example",
                    "statusCheck": True, "statusCheckUrl": "http://10.0.0.5:32400/web",
                    "statusCheckAllowInsecure": True, "tags": ["media"]}
    assert wiki == {"title": "Wiki", "icon": "mdi-book", "url": "https://wiki"}
    # En terug: de import van Dashy leest het weer.
    from app.routers.importexport import _parse_import
    back = {g: svcs for _, gs in _parse_import(r.text) for g, svcs in gs}
    got = next(v for k, v in back.items() if k.endswith("Media"))
    assert got[0]["icon"] == "plex" and got[0]["check"]["target"] == "http://10.0.0.5:32400/web"


async def test_authentik_tokens_zonder_vervaldatum():
    import httpx

    from app.integrations.authentik import Authentik

    tokens = [{"identifier": "homepage", "intent": "api", "expiring": True, "expires": "2027-01-01T00:00:00Z"},
              {"identifier": "backup-script", "intent": "api", "expiring": False, "user_obj": {"username": "jonas"},
               "description": "nachtelijke back-up"},
              {"identifier": "ak-outpost-1-api", "intent": "api", "expiring": False, "managed": "goauthentik.io/outpost/1"},
              {"identifier": "imap", "intent": "app_password", "expiring": False},
              {"identifier": "herstel", "intent": "recovery", "expiring": False}]

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/core/tokens/":
            return httpx.Response(200, json={"results": tokens})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"detail": "Not found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert (info["tokens zonder vervaldatum"]["value"], info["tokens zonder vervaldatum"]["level"]) == (2, "warn")
    table = next(s for s in d["sections"] if s["title"] == "tokens die nooit verlopen")
    assert [[c["v"] for c in r] for r in table["rows"]] == [
        ["backup-script", "API", "jonas", "nachtelijke back-up"], ["imap", "app-wachtwoord", "—", "—"]]


def test_clusterforge_state_tags():
    from app.clusterforge_sync import state_tags
    assert state_tags({"reboot_required": True, "updates_security": 3}) == ["herstart", "updates"]
    assert state_tags({"reboot_required": False, "updates_security": 0}) == []
    assert state_tags({"updates_security": "x"}) == []


async def test_clusterforge_herstart_tag(authed, cfn):  # noqa: F811 (fixture)
    from app import clusterforge_sync as cfs
    from app.models import Service

    from .test_clusterforge import _api, _tile
    from .test_clusterforge_beheer import _state
    from .test_integrations import _group
    from .test_meldingen_onderhoud import _db

    fake, http = cfn
    fake.nodes[0]["reboot_required"] = True
    fake.nodes[0]["updates_security"] = 2
    src = await _tile(authed, await _group(authed), await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).status_code == 200
    _agen, db = await _db()
    _, tiles = await _state(db)
    db1 = next(t for t in tiles if t.name == "db1")
    assert {"herstart", "updates"} <= set(db1.tags)
    db1_id = db1.id
    fake.nodes[0]["reboot_required"] = False
    fake.nodes[0]["updates_security"] = 0
    await cfs.sync(db, http)
    await db.commit()
    await db.refresh(await db.get(Service, db1_id))
    assert not {"herstart", "updates"} & set((await db.get(Service, db1_id)).tags)
    await db.close()


async def test_security_dashy_export_en_import_links(authed):
    """Ronde 25 nr. 7: de Dashy-export lekt geen webhook, SNMP-community of notities; geen javascript:-links via een
    import van homepage.dev (services en bladwijzers)."""
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    for body in ({"name": "Hook", "url": "https://a", "notes": "notitie-geheim",
                  "check": {"type": "http", "webhook": "https://discord.com/api/webhooks/1/geheimhook"}},
                 {"name": "Switch", "check": {"type": "snmp", "target": "10.0.0.2", "community": "geheimcommunity",
                                              "oid": "1.3.6.1.2.1.1.3.0"}}):
        r = await authed.post("/api/services", json={"group_id": gid, **body})
        assert r.status_code == 201, r.text
    text = (await authed.get("/api/export?format=dashy")).text
    for secret in ("geheimhook", "geheimcommunity", "notitie-geheim", "webhooks"):
        assert secret not in text
    bad = "- G:\n    - Svc:\n        href: javascript:alert(1)\n        icon: javascript:alert(2)\n"
    assert (await authed.post("/api/import", json={"yaml": bad})).status_code == 200
    lay = (await authed.get("/api/layout")).json()
    svc = next(s for p in lay["pages"] for g in p["groups"] for s in g["services"] if s["name"] == "Svc")
    assert not str(svc.get("url") or "").startswith("javascript") and "javascript" not in str(svc.get("icon") or "")
