"""BACKLOG J3: nieuwe proxy hosts in NPM vanzelf als tegel, dode tegels vanzelf naar het archief (allebei opt-in)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import AppState, Group, Notification, Page, Service, ServiceState
from app.monitoring import autotegels, watchers

from .test_capacity import _db


class _FakeNpm:
    def __init__(self, hosts):
        self.hosts = hosts

    async def proxy_hosts(self):
        return self.hosts


def _h(name, enabled=True):
    return {"domain_names": [f"{name}.jbogaert.be"], "certificate_id": 1, "enabled": enabled}


async def _base(db):
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    g = Group(page_id=page.id, name="Netwerk", position=0)
    db.add(g)
    await db.flush()
    npm = Service(group_id=g.id, name="NPM", url="http://192.168.0.245:81", type="npm", config={})
    db.add(npm)
    await db.commit()
    return g, npm


async def test_npm_vanzelf(authed, monkeypatch):
    agen, db = await _db()
    g, npm = await _base(db)
    db.add(Service(group_id=g.id, name="Plex", url="https://plex.jbogaert.be"))
    await db.commit()
    hosts = [_h("plex"), _h("sonarr")]
    monkeypatch.setattr(watchers, "build", lambda svc, clients: _FakeNpm(hosts))

    await watchers.watch_npm(db, None)  # eerste ronde: alles gezien, niets
    await db.commit()
    hosts += [_h("radarr"), _h("uit", enabled=False)]
    await watchers.watch_npm(db, None)  # uit: alleen een melding
    await db.commit()
    assert not (await db.execute(select(Service).where(Service.name == "radarr"))).scalars().first()

    await autotegels.save(db, {"npm": True})
    hosts += [_h("lidarr"), _h("weg", enabled=False)]
    await watchers.watch_npm(db, None)
    await db.commit()
    new = (await db.execute(select(Group).where(Group.name == "Nieuw"))).scalars().one()
    tiles = (await db.execute(select(Service).where(Service.group_id == new.id))).scalars().all()
    assert [(t.name, t.url, t.check["type"]) for t in tiles] == [("lidarr", "https://lidarr.jbogaert.be", "http")]
    titles = [n.title for n in (await db.execute(select(Notification))).scalars()]
    assert "1 nieuwe tegel uit NPM" in titles
    assert any(t.startswith("1 nieuwe host") for t in titles)  # "weg" staat uit in NPM: alleen gemeld
    await agen.aclose()


async def test_dode_tegels_naar_archief(authed):
    agen, db = await _db()
    g, _ = await _base(db)
    old = datetime.now(timezone.utc) - timedelta(days=20)
    dood = Service(group_id=g.id, name="Dood", url="http://192.168.0.60", check={"type": "http", "interval": 60})
    kort = Service(group_id=g.id, name="Kort", url="http://192.168.0.61", check={"type": "http", "interval": 60})
    node = Service(group_id=g.id, name="pve1", url="https://192.168.0.10:8006", type="proxmox", config={},
                   check={"type": "http"})
    db.add_all([dood, kort, node])
    await db.flush()
    db.add_all([ServiceState(service_id=dood.id, status="down", since=old),
                ServiceState(service_id=kort.id, status="down", since=datetime.now(timezone.utc) - timedelta(days=2)),
                ServiceState(service_id=node.id, status="down", since=old)])
    await db.commit()
    ids = (dood.id, g.id)

    assert await autotegels.archive_dead(db) == 0  # staat uit
    r = await authed.put("/api/opruimen/auto", json={"npm": False, "archive": True, "archive_days": 14})
    assert r.status_code == 200 and r.json()["archive"] is True
    assert await autotegels.archive_dead(db) == 1
    await db.commit()

    r = await authed.get("/api/opruimen")
    got = {c["name"]: c for c in r.json()["candidates"]}
    assert got["Dood"]["reason"] == "archief" and got["Dood"]["terug"] is True
    assert got["pve1"]["reason"] == "down" and r.json()["auto"]["archive_days"] == 14  # node: niet in het archief

    r = await authed.post(f"/api/opruimen/terug/{ids[0]}")
    assert r.status_code == 200, r.text
    db.expire_all()
    s = await db.get(Service, ids[0])
    assert s.group_id == ids[1] and not s.check.get("paused") and "auto_weg" not in s.config
    # Teruggezet: niet meteen opnieuw weg, ook al is hij al 20 dagen down.
    assert await autotegels.archive_dead(db) == 0
    assert (await authed.post(f"/api/opruimen/terug/{ids[0]}")).status_code == 409
    assert await db.get(AppState, autotegels.KEY) is not None
    await agen.aclose()
