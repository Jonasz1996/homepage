"""Plugin Tegels per groep (Jonas, 2026-12-07): per alleen-lezen account (en dus per Authentik-groep) tags kiezen."""

from app import viewer
from app.models import Service

from .test_alleen_lezen import _kijker
from .test_capacity import _db
from .test_integrations import _svc


async def _tags(sid: int, tags: list[str]) -> None:
    agen, db = await _db()
    try:
        (await db.get(Service, sid)).tags = tags
        await db.commit()
    finally:
        await agen.aclose()


def _names(layout: dict) -> set[str]:
    return {s["name"] for p in layout["pages"] for g in p["groups"] for s in g["services"]}


async def test_kijker_ziet_alleen_tegels_met_zijn_tags(authed):
    page = (await authed.post("/api/pages", json={"name": "Thuis"})).json()["id"]
    media = (await authed.post("/api/groups", json={"page_id": page, "name": "Media"})).json()["id"]
    lab = (await authed.post("/api/groups", json={"page_id": page, "name": "Lab"})).json()["id"]
    plex = await _svc(authed, media, "", "https://plex.jbogaert.be", name="Plex")
    pve = await _svc(authed, lab, "", "https://pve.jbogaert.be", name="PVE")
    await _tags(plex, ["Gezin", "media"])
    await _tags(pve, ["lab"])
    c, info = await _kijker(authed)
    try:
        assert _names((await c.get("/api/layout")).json()) >= {"Plex", "PVE"}
        # Alleen de beheerder kiest, en de tags zijn gewone tags.
        assert (await c.put(f"/api/users/{info['id']}/tags", json={"tags": ["gezin"]})).status_code == 403
        assert (await authed.put(f"/api/users/{info['id']}/tags", json={"tags": ["x" * 40]})).status_code == 422
        r = await authed.put(f"/api/users/{info['id']}/tags", json={"tags": ["gezin", "Gezin "]})
        assert r.status_code == 200 and r.json()["tags"] == ["gezin"]
        assert [u["tags"] for u in (await authed.get("/api/users")).json()["users"] if u["id"] == info["id"]] == [["gezin"]]
        lay = (await c.get("/api/layout")).json()
        assert _names(lay) == {"Plex"}
        # Een groep zonder tegels die hij mag zien, valt weg.
        assert [g["name"] for p in lay["pages"] for g in p["groups"]] == ["Media"]
        st = (await c.get("/api/overzicht?delen=status")).json()["delen"]["status"]
        assert str(pve) not in st
        assert (await c.get(f"/api/services/{pve}/history?range=24h")).status_code == 404
        assert (await c.get(f"/api/services/{plex}/history?range=24h")).status_code == 200
        # De beheerder ziet nog alles.
        assert _names((await authed.get("/api/layout")).json()) >= {"Plex", "PVE"}
        # Plugin uit: weer alles, en kiezen kan niet meer.
        assert (await authed.put("/api/plugins/groeptegels", json={"aan": False})).status_code == 200
        assert _names((await c.get("/api/layout")).json()) >= {"Plex", "PVE"}
        assert (await authed.put(f"/api/users/{info['id']}/tags", json={"tags": []})).status_code == 404
        assert (await authed.put("/api/plugins/groeptegels", json={"aan": True})).status_code == 200
        # Leeg = alle tegels.
        assert (await authed.put(f"/api/users/{info['id']}/tags", json={"tags": []})).json()["tags"] == []
        assert _names((await c.get("/api/layout")).json()) >= {"Plex", "PVE"}
        # Verwijderen ruimt de keuze op.
        await authed.put(f"/api/users/{info['id']}/tags", json={"tags": ["lab"]})
        assert (await authed.delete(f"/api/users/{info['id']}")).status_code == 200
        agen, db = await _db()
        try:
            assert str(info["id"]) not in await viewer.chosen_tags(db)
        finally:
            await agen.aclose()
    finally:
        await c.aclose()


def test_tile_matches():
    assert viewer.tile_matches(None, [])
    assert viewer.tile_matches({"gezin"}, ["Gezin"])
    assert not viewer.tile_matches({"gezin"}, ["lab"]) and not viewer.tile_matches({"gezin"}, None)
