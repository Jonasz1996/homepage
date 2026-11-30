"""Favorieten per gebruiker, ook voor een alleen-lezen account (BACKLOG J1)."""

from .test_alleen_lezen import _kijker
from .test_overzicht import _group, _svc


async def test_favorieten(authed):
    g = await _group(authed)
    a = await _svc(authed, g, "", "https://plex.jbogaert.be", name="Plex")
    b = await _svc(authed, g, "", "https://jellyfin.jbogaert.be", name="Jellyfin")
    assert (await authed.get("/api/favorieten")).json() == {"ids": []}
    r = await authed.put("/api/favorieten", json={"ids": [b, a, b, 99999]})
    assert r.json() == {"ids": [b, a]}  # volgorde blijft, dubbels en onbekende weg
    assert (await authed.delete(f"/api/services/{b}")).status_code == 200
    assert (await authed.get("/api/favorieten")).json() == {"ids": [a]}
    assert (await authed.put("/api/favorieten", json={"ids": list(range(41))})).status_code == 422

    c, _ = await _kijker(authed)
    try:
        assert (await c.get("/api/favorieten")).json() == {"ids": []}  # eigen lijst
        assert (await c.put("/api/favorieten", json={"ids": [a]})).json() == {"ids": [a]}
    finally:
        await c.aclose()
    assert (await authed.get("/api/favorieten")).json() == {"ids": [a]}
