"""Ronde 21: tags bij een import (Kuma, Dashy), ping-pakketgrootte, extra Authentik-alarmen."""
import json

import yaml

from app.routers.importexport import kuma_tags, parse_dashy, parse_kuma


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
