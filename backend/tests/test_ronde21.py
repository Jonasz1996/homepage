"""Ronde 21: tags bij een import (Kuma, Dashy), ping-pakketgrootte, extra Authentik-alarmen."""
import json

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
    assert tags["Databasecluster"] == ["clusterforge", "databasecluster"] and tags["hp1"] == ["clusterforge", "homepage"]
    assert tags["losse-vm"] == ["clusterforge"]
    hp1 = next(t for t in tiles if t.name == "hp1")
    hp1.tags = [*hp1.tags, "kelder"]
    hp1_id = hp1.id
    await db.commit()
    # Opnieuw synchroniseren zonder wijziging: niets "bijgewerkt", de eigen tag blijft.
    r = await cfs.sync(db, http)
    await db.commit()
    assert r["changed"] == 0
    assert (await db.get(Service, hp1_id)).tags == ["clusterforge", "homepage", "kelder"]
    # hp1 naar het databasecluster: de oude cluster-tag gaat weg, de eigen tag blijft.
    fake.nodes[2] = {**fake.nodes[2], "cluster_id": CL["databasecluster"]}
    await cfs.sync(db, http, force=True)
    await db.commit()
    await db.refresh(await db.get(Service, hp1_id))
    assert (await db.get(Service, hp1_id)).tags == ["clusterforge", "databasecluster", "kelder"]
    await db.close()
