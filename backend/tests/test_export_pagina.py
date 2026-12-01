"""Ronde 14 nr. 5: één pagina exporteren, en weer importeren als nieuwe pagina."""
import yaml


async def _page(authed, name, group, tile):
    pid = (await authed.post("/api/pages", json={"name": name})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": group})).json()["id"]
    await authed.post("/api/services", json={"group_id": gid, "name": tile, "url": "https://x.example"})
    return pid


async def test_een_pagina(authed):
    a = await _page(authed, "Media & Co", "Films", "Plex")
    await _page(authed, "Netwerk", "Routers", "OPNsense")
    r = await authed.get(f"/api/export?page_id={a}")
    assert r.status_code == 200
    assert 'filename="homepage-media-co.yaml"' in r.headers["content-disposition"]
    doc = yaml.safe_load(r.text)
    assert [p["name"] for p in doc["pages"]] == ["Media & Co"]
    assert doc["pages"][0]["groups"][0]["services"][0]["name"] == "Plex"
    # Terug importeren: een nieuwe pagina met dezelfde naam.
    assert ((await authed.post("/api/import", json={"yaml": r.text})).json() | {"page_id": 0}) == {"groups": 1, "services": 1, "page_id": 0}
    names = [p["name"] for p in (await authed.get("/api/layout")).json()["pages"]]
    assert names.count("Media & Co") == 2 and names.count("Netwerk") == 1


async def test_alles_en_onbekend(authed):
    await _page(authed, "Een", "G", "T")
    r = await authed.get("/api/export")
    assert 'filename="homepage-export.yaml"' in r.headers["content-disposition"]
    assert (await authed.get("/api/export?page_id=999999")).status_code == 404
