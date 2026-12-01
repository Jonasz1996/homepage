"""Ronde 21: tags bij een import (Kuma, Dashy), ping-pakketgrootte, extra Authentik-alarmen."""
import json

import pytest
import yaml

from app.routers.importexport import kuma_tags, parse_dashy, parse_kuma

from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)


def test_kuma_tags():
    m = {"tags": [{"name": "media", "value": ""}, {"name": "zone", "value": "kelder"}, {"name": "<x>"},
                  {"name": "Media"}, "los", 12, None]}
    assert kuma_tags(m) == ["media", "zone:kelder", "los"]
    assert kuma_tags({}) == [] and kuma_tags({"tags": "media"}) == []


def test_kuma_en_dashy_nemen_tags_mee():
    data = {"monitorList": [{"id": 1, "name": "Plex", "type": "http", "url": "https://plex.example",
                             "tags": [{"name": "media", "value": ""}]},
                            {"id": 2, "name": "Raar", "type": "real-browser", "tags": [{"name": "x"}]}]}
    svcs = {s["name"]: s for s in parse_kuma(data)[0][1][0][1]}
    assert svcs["Plex"]["tags"] == ["media"] and svcs["Raar"]["tags"] == ["x"]
    dashy = {"sections": [{"name": "S", "items": [{"title": "Plex", "url": "https://plex.example",
                                                   "tags": ["media", "film", "<x>"]}, {"title": "Kaal"}]}]}
    items = {s["name"]: s for s in parse_dashy(dashy)[0][1][0][1]}
    assert items["Plex"]["tags"] == ["media", "film"] and items["Kaal"]["tags"] == []


async def test_import_met_tags_en_voorvertoning(authed):
    doc = json.dumps({"monitorList": [{"id": 1, "name": "Plex", "type": "http", "url": "https://plex.example",
                                       "tags": [{"name": "media", "value": ""}, {"name": "zone", "value": "kelder"}]}]})
    r = (await authed.post("/api/import/preview", json={"yaml": doc})).json()
    assert r["pages"][0]["groups"][0]["services"][0]["tags"] == ["media", "zone:kelder"]
    assert (await authed.post("/api/import", json={"yaml": doc})).status_code == 200
    dashy = yaml.safe_dump({"sections": [{"name": "S", "items": [{"title": "Jelly", "url": "https://jelly.example",
                                                                  "tags": ["media"]}]}]})
    assert (await authed.post("/api/import", json={"yaml": dashy})).status_code == 200
    layout = (await authed.get("/api/layout")).json()
    tags = {s["name"]: s["tags"] for p in layout["pages"] for g in p["groups"] for s in g["services"]}
    assert tags["Plex"] == ["media", "zone:kelder"] and tags["Jelly"] == ["media"]


async def test_clusterforge_tegels_krijgen_tags(authed, cfn):  # noqa: F811 (fixture)
    from app import clusterforge_sync as cfs
    from app.models import Service

    from .test_clusterforge import _api, _tile
    from .test_clusterforge_beheer import CL, _state
    from .test_integrations import _group
    from .test_meldingen_onderhoud import _db

    fake, http = cfn
    src = await _tile(authed, await _group(authed), await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).status_code == 200
    _agen, db = await _db()
    _, tiles = await _state(db)
    tags = {t.name: t.tags for t in tiles}
    assert tags["Databasecluster"] == ["clusterforge", "databasecluster", "prod"] and tags["hp1"] == ["clusterforge", "homepage", "prod", "db"]
    assert tags["losse-vm"] == ["clusterforge"]
    hp1 = next(t for t in tiles if t.name == "hp1")
    hp1.tags = [*hp1.tags, "kelder"]
    hp1_id = hp1.id
    await db.commit()
    # Opnieuw synchroniseren zonder wijziging: niets "bijgewerkt", de eigen tag blijft.
    r = await cfs.sync(db, http)
    await db.commit()
    assert r["changed"] == 0
    assert (await db.get(Service, hp1_id)).tags == ["clusterforge", "homepage", "prod", "db", "kelder"]
    # hp1 naar het databasecluster: de oude cluster-tag gaat weg, de eigen tag blijft.
    fake.nodes[2] = {**fake.nodes[2], "cluster_id": CL["databasecluster"]}
    await cfs.sync(db, http, force=True)
    await db.commit()
    await db.refresh(await db.get(Service, hp1_id))
    assert (await db.get(Service, hp1_id)).tags == ["clusterforge", "databasecluster", "prod", "db", "kelder"]
    await db.close()


def test_ping_size():
    from app.monitoring.checks import ping_args
    from app.routers.importexport import kuma_check
    from app.schemas import CheckIn

    assert ping_args("10.0.0.1", {}) == ["ping", "-c", "3", "-i", "0.2", "-W", "2", "-n", "10.0.0.1"]
    assert ping_args("10.0.0.1", {"ping_size": 1472})[-3:] == ["-s", "1472", "10.0.0.1"]
    assert "-s" not in ping_args("h", {"ping_size": 56}) and "-s" not in ping_args("h", {"ping_size": "x"})
    assert CheckIn(type="ping", target="h", ping_size=1472).ping_size == 1472
    assert CheckIn(type="tcp", target="h:1", ping_size=1472).ping_size is None
    with pytest.raises(ValueError, match="65500"):
        CheckIn(type="ping", target="h", ping_size=70000)
    # Kuma: packetSize, ping_count (2.0) en de poort van een DNS-monitor.
    c = kuma_check({"type": "ping", "hostname": "h", "packetSize": 1472, "ping_count": 5})
    assert c["ping_size"] == 1472 and c["ping_count"] == 5
    c = kuma_check({"type": "ping", "hostname": "h", "packetSize": 56, "ping_count": 3})
    assert "ping_size" not in c and "ping_count" not in c
    c = kuma_check({"type": "dns", "hostname": "x.be", "port": 5353, "dns_resolve_server": "1.1.1.1"})
    assert c["dns_port"] == 5353
    assert "dns_port" not in kuma_check({"type": "dns", "hostname": "x.be", "port": 53})
    assert CheckIn.model_validate({**kuma_check({"type": "ping", "hostname": "h", "packetSize": 9000}),
                                   "target": "h"}).ping_size == 9000


async def test_tags_niet_naar_buiten_en_kijker_alleen_eigen_paginas(authed):
    """Ronde 21 nr. 7: geen tags op de statuspagina, de badges of de feed; een kijker ziet ze alleen op zijn pagina's."""
    import httpx

    from app.main import app
    from app.routers import statuspagina

    from .test_alleen_lezen import _kijker

    thuis = (await authed.post("/api/pages", json={"name": "Thuis"})).json()["id"]
    lab = (await authed.post("/api/pages", json={"name": "Lab"})).json()["id"]
    g1 = (await authed.post("/api/groups", json={"page_id": thuis, "name": "Media"})).json()["id"]
    g2 = (await authed.post("/api/groups", json={"page_id": lab, "name": "Servers"})).json()["id"]
    plex = (await authed.post("/api/services", json={"group_id": g1, "name": "Plex", "url": "https://plex.example",
                                                     "check": {"type": "http"}, "tags": ["tagmedia"]})).json()["id"]
    (await authed.post("/api/services", json={"group_id": g2, "name": "PVE", "tags": ["taggeheim"]})).json()
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    r = await authed.put("/api/statuspagina", json={"enabled": True, "title": "Thuis", "intro": "",
                                                     "tiles": [{"id": plex}]})
    assert r.status_code == 200, r.text
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    for path in ("/api/openbaar/status", "/api/openbaar/status.atom", f"/api/openbaar/badge/{plex}.svg",
                 f"/api/openbaar/badge/{plex}/uptime.svg"):
        resp = await anon.get(path)
        assert resp.status_code == 200, (path, resp.text)
        assert "tagmedia" not in resp.text, path
    c, info = await _kijker(authed)
    try:
        layout = (await c.get("/api/layout")).json()
        tags = {s["name"]: s["tags"] for p in layout["pages"] for g in p["groups"] for s in g["services"]}
        assert tags == {"Plex": ["tagmedia"], "PVE": ["taggeheim"]}
        assert (await authed.put(f"/api/users/{info['id']}/paginas", json={"paginas": [thuis]})).status_code == 200
        text = (await c.get("/api/layout")).text
        assert "tagmedia" in text and "taggeheim" not in text
        assert "taggeheim" not in (await c.get("/api/overzicht?delen=status")).text
    finally:
        await c.aclose()
        await anon.aclose()


async def test_export_zonder_lege_tags(authed):
    """Ronde 21 nr. 8: tegels zonder tags zetten geen `tags: []` in de export; het zoeken op #tag gebeurt in de
    browser op /api/layout, dat de tags al meegeeft."""
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    for i in range(3):
        await authed.post("/api/services", json={"group_id": gid, "name": f"Kaal {i}"})
    await authed.post("/api/services", json={"group_id": gid, "name": "Plex", "tags": ["media"]})
    text = (await authed.get("/api/export")).text
    assert text.count("tags:") == 1 and "[]" not in text
    doc = yaml.safe_load(text)
    assert [s.get("tags") for s in doc["pages"][-1]["groups"][0]["services"]] == [None, None, None, ["media"]]
    layout = (await authed.get("/api/layout")).json()
    assert all(isinstance(s["tags"], list) for p in layout["pages"] for g in p["groups"] for s in g["services"])
    homepage = (await authed.get("/api/export?format=homepage")).text
    assert "tags" not in homepage
