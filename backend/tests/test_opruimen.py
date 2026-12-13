"""Tegels opruimen in bulk: archief en lang down in één keer weg, en ClusterForge maakt ze niet opnieuw."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import ApiConnection, AppState, Group, Page, Service, ServiceState
from app.monitoring import clusterforge

from .test_capacity import _db


def _layout(*tiles):
    return {"version": "v1", "managed_by": "clusterforge",
            "groups": [{"name": "Media", "tiles": [
                {"key": k, "app": a, "name": n, "icon": f"{a}.png", "href": f"https://{a}.example.com",
                 "description": "", "api": "", "gone": False} for k, a, n in tiles]}]}


async def _fill(db):
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    media = Group(page_id=page.id, name="Media", position=0)
    archief = Group(page_id=page.id, name="Opruimen", position=1, collapsed=True)
    db.add_all([media, archief])
    conn = ApiConnection(name="cf", kind="clusterforge", url="http://cf.lan:8080")
    db.add(conn)
    await db.flush()
    cf = {"managed_by": clusterforge.MANAGED, "cf_api": conn.id}
    old = datetime.now(timezone.utc) - timedelta(days=20)
    tiles = {
        "plex": Service(group_id=archief.id, name="Plex", url="https://plex.example.com", type="clusterforge",
                        config={**cf, "cf_key": "plex@plex1", "cf_weg": "2026-11-01"}, check={"type": "http", "paused": True}),
        "readarr": Service(group_id=media.id, name="Readarr", url="https://readarr.example.com", type="clusterforge",
                           config={**cf, "cf_key": "readarr@docker"}, check={"type": "http", "interval": 60}),
        "gimp": Service(group_id=media.id, name="Gimp", url="http://192.168.40.50:3000", check={"type": "http", "interval": 60}),
        "kort": Service(group_id=media.id, name="Even weg", url="http://192.168.40.51", check={"type": "http", "interval": 60}),
        "ok": Service(group_id=media.id, name="Jellyfin", url="http://192.168.40.52", check={"type": "http", "interval": 60}),
    }
    db.add_all(tiles.values())
    await db.flush()
    db.add_all([
        ServiceState(service_id=tiles["readarr"].id, status="down", since=old, last_error="ConnectError"),
        ServiceState(service_id=tiles["gimp"].id, status="down", since=old),
        ServiceState(service_id=tiles["kort"].id, status="down", since=datetime.now(timezone.utc) - timedelta(hours=3)),
        ServiceState(service_id=tiles["ok"].id, status="up", since=old),
    ])
    await db.commit()
    return conn, {k: s.id for k, s in tiles.items()}


async def test_opruimen_in_bulk(authed):
    agen, db = await _db()
    conn, ids = await _fill(db)
    conn_id = conn.id

    r = await authed.get("/api/opruimen")
    assert r.status_code == 200, r.text
    got = {c["name"]: c for c in r.json()["candidates"]}
    assert set(got) == {"Plex", "Readarr", "Gimp"}  # niet wat pas down is of gewoon werkt
    assert got["Plex"]["reason"] == "archief" and got["Readarr"]["reason"] == "down"
    assert got["Readarr"]["clusterforge"] and not got["Gimp"]["clusterforge"]
    assert got["Readarr"]["error"] == "ConnectError"
    r = await authed.get("/api/opruimen?days=1")  # met 1 dag ook nog niet: 3 uur down
    assert "Even weg" not in {c["name"] for c in r.json()["candidates"]}

    r = await authed.post("/api/opruimen", json={"ids": [ids["plex"], ids["readarr"], ids["gimp"]]})
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == 3
    db.expire_all()
    left = {s.name for s in (await db.execute(select(Service))).scalars()}
    assert left == {"Even weg", "Jellyfin"}
    hidden = (await db.get(AppState, "cf_verborgen")).value["keys"]
    assert hidden == {"plex@plex1": "Plex", "readarr@docker": "Readarr"}
    r = await authed.get("/api/opruimen")
    assert r.json()["candidates"] == []
    assert [h["key"] for h in r.json()["hidden"]] == ["plex@plex1", "readarr@docker"]
    # Dezelfde lijst los, voor API-beheer (ronde 1 nr. 7).
    assert (await authed.get("/api/opruimen/verborgen")).json() == r.json()["hidden"]

    # De sync maakt de opgeruimde tegels niet opnieuw, wel een nieuwe.
    conn = await db.get(ApiConnection, conn_id)
    layout = _layout(("readarr@docker", "readarr", "Readarr"), ("sonarr@docker", "sonarr", "Sonarr"))
    await clusterforge.apply(db, conn, layout)
    await db.commit()
    assert {s.name for s in (await db.execute(select(Service))).scalars()} == {"Even weg", "Jellyfin", "Sonarr"}

    # Terugzetten: de volgende sync maakt hem opnieuw.
    r = await authed.delete("/api/opruimen/verborgen/readarr@docker")
    assert r.status_code == 200, r.text
    assert (await authed.delete("/api/opruimen/verborgen/readarr@docker")).status_code == 404
    db.expire_all()
    conn = await db.get(ApiConnection, conn_id)
    await clusterforge.apply(db, conn, layout)
    await db.commit()
    assert "Readarr" in {s.name for s in (await db.execute(select(Service))).scalars()}

    # Een onbekende id: niets weg.
    r = await authed.post("/api/opruimen", json={"ids": [ids["ok"], 99999]})
    assert r.status_code == 404
    db.expire_all()
    assert (await db.get(Service, ids["ok"])) is not None
    await agen.aclose()


async def test_lege_lijst_mag_niet(authed):
    assert (await authed.post("/api/opruimen", json={"ids": []})).status_code == 422


async def test_dubbele_link_in_de_lijst(authed):
    agen, db = await _db()
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    g = Group(page_id=page.id, name="Tools", position=0)
    db.add(g)
    await db.flush()
    db.add_all([
        Service(group_id=g.id, name="Llm api", url="https://filebrowser.example.com/"),
        Service(group_id=g.id, name="Filebrowser", url="https://filebrowser.example.com"),
        Service(group_id=g.id, name="pve1", url="https://192.168.40.10:8006", type="proxmox", config={"node": "pve1"}),
        Service(group_id=g.id, name="pve2", url="https://192.168.40.10:8006", type="proxmox", config={"node": "pve2"}),
    ])
    await db.commit()
    r = await authed.get("/api/opruimen")
    got = r.json()["candidates"]
    assert [(c["name"], c["reason"], c["error"]) for c in got] == [("Llm api", "dubbel", "zelfde link als Filebrowser")]
    await agen.aclose()


async def test_dubbele_groep_van_de_sync_samengevoegd(client):
    agen, db = await _db()
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    media = Group(page_id=page.id, name="Media", position=0)
    platform = Group(page_id=page.id, name="Media-platform", position=1003)
    eigen = Group(page_id=page.id, name="Media apps", position=2)  # zelf gemaakt: blijft
    db.add_all([media, platform, eigen])
    conn = ApiConnection(name="cf", kind="clusterforge", url="http://cf.lan:8080")
    db.add(conn)
    await db.flush()
    db.add_all([Service(group_id=media.id, name="Jellyfin", position=0),
                Service(group_id=platform.id, name="Immich", position=0)])
    await db.commit()
    stats = await clusterforge.apply(db, conn, _layout(("sonarr@docker", "sonarr", "Sonarr")) | {
        "groups": [{"name": "Media-platform", "tiles": [{"key": "sonarr@docker", "app": "sonarr", "name": "Sonarr",
                                                         "icon": "", "href": "https://sonarr.example.com", "gone": False}]}]})
    await db.commit()
    assert stats["merged"] == 1
    groups = {g.name for g in (await db.execute(select(Group))).scalars()}
    assert groups == {"Media", "Media apps"}
    where = {s.name: s.group_id for s in (await db.execute(select(Service))).scalars()}
    assert where == {"Jellyfin": media.id, "Immich": media.id, "Sonarr": media.id}
    await agen.aclose()


def test_soort_van_een_groep():
    assert clusterforge.category_of("Media-platform") == "Media"
    assert clusterforge.category_of("AI apps") == "AI"
    assert clusterforge.category_of("Platform") is None
