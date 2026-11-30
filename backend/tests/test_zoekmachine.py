"""Ronde 5 nr. 5: de zoekmachine voor ?vraag in het zoekveld."""


async def test_zoekmachine(authed):
    r = (await authed.get("/api/zoekmachine")).json()
    assert r["soort"] == "duckduckgo" and r["url"] == "https://duckduckgo.com/?q=" and len(r["keuzes"]) == 4

    r = await authed.put("/api/zoekmachine", json={"soort": "google", "adres": "https://genegeerd"})
    assert r.json()["url"] == "https://www.google.com/search?q=" and r.json()["adres"] == ""

    assert (await authed.put("/api/zoekmachine", json={"soort": "searxng"})).status_code == 422
    assert (await authed.put("/api/zoekmachine", json={"soort": "searxng", "adres": "javascript:alert(1)"})).status_code == 422
    assert (await authed.put("/api/zoekmachine", json={"soort": "bing"})).status_code == 422
    r = await authed.put("/api/zoekmachine", json={"soort": "searxng", "adres": " https://zoek.lan/ "})
    assert r.json()["url"] == "https://zoek.lan/search?q=" and r.json()["naam"] == "SearXNG"
    assert (await authed.get("/api/zoekmachine")).json()["url"] == "https://zoek.lan/search?q="


async def test_kijker_niet(authed):
    pw = (await authed.post("/api/users", json={"username": "kijkers"})).json()["password"]
    authed.cookies.clear()
    await authed.post("/api/auth/login", json={"username": "kijkers", "password": pw})
    assert (await authed.get("/api/zoekmachine")).status_code in (401, 403)
