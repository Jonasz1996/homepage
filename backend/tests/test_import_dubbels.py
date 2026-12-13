"""Ronde 15 nr. 2: de voorvertoning markeert tegels die al op het dashboard staan (zelfde adres of checkdoel)."""
import json

import yaml

from app.routers.importexport import exists, known_targets


def test_vergelijken():
    known = known_targets([("https://Plex.example/", None), (None, {"type": "tcp", "target": "192.168.40.20:22"}),
                           ("", {})])
    assert known == {"https://plex.example", "192.168.40.20:22"}
    assert exists({"url": "https://plex.example"}, known)
    assert exists({"url": None, "check": {"type": "tcp", "target": "192.168.40.20:22"}}, known)
    assert not exists({"url": "https://jelly.example", "check": {}}, known)
    assert not exists({"url": ""}, known)


async def test_voorvertoning(authed):
    first = yaml.safe_dump([{"G": [{"Plex": {"href": "https://plex.example/"}}]}])
    assert (await authed.post("/api/import", json={"yaml": first})).status_code == 200
    doc = json.dumps({"monitorList": [
        {"id": 1, "name": "Plex", "type": "http", "url": "https://PLEX.example"},
        {"id": 2, "name": "Nieuw", "type": "http", "url": "https://nieuw.example"}]})
    r = (await authed.post("/api/import/preview", json={"yaml": doc})).json()
    rows = {s["name"]: s["exists"] for s in r["pages"][0]["groups"][0]["services"]}
    assert rows == {"Plex": True, "Nieuw": False} and r["existing"] == 1
