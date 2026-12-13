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
    return {"domain_names": [f"{name}.example.com"], "certificate_id": 1, "enabled": enabled}


async def _base(db):
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    g = Group(page_id=page.id, name="Netwerk", position=0)
    db.add(g)
    await db.flush()
    npm = Service(group_id=g.id, name="NPM", url="http://192.168.40.245:81", type="npm", config={})
    db.add(npm)
    await db.commit()
    return g, npm


async def test_npm_vanzelf(authed, monkeypatch):
    agen, db = await _db()
    g, npm = await _base(db)
    db.add(Service(group_id=g.id, name="Plex", url="https://plex.example.com"))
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
    assert [(t.name, t.url, t.check["type"]) for t in tiles] == [("lidarr", "https://lidarr.example.com", "http")]
    titles = [n.title for n in (await db.execute(select(Notification))).scalars()]
    assert "1 nieuwe tegel uit NPM" in titles
    assert any(t.startswith("1 nieuwe host") for t in titles)  # "weg" staat uit in NPM: alleen gemeld
    await agen.aclose()


async def test_dode_tegels_naar_archief(authed):
    agen, db = await _db()
    g, _ = await _base(db)
    old = datetime.now(timezone.utc) - timedelta(days=20)
    dood = Service(group_id=g.id, name="Dood", url="http://192.168.40.60", check={"type": "http", "interval": 60})
    kort = Service(group_id=g.id, name="Kort", url="http://192.168.40.61", check={"type": "http", "interval": 60})
    node = Service(group_id=g.id, name="pve1", url="https://192.168.40.10:8006", type="proxmox", config={},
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


class _FakePortainer:
    def __init__(self, containers, envs=None):
        self.containers_ = containers
        self.envs_ = envs if envs is not None else [{"Id": 1, "Status": 1}, {"Id": 2, "Status": 2}]

    async def envs(self):
        return self.envs_

    async def containers(self, env_id):
        assert env_id == 1  # een omgeving die offline is, niet vragen
        return self.containers_


def _c(cname, **labels):
    return {"Names": [f"/{cname}"], "Labels": {f"homepage.{k}": v for k, v in labels.items()} | {"other": "x"}}


async def test_docker_labels(authed, monkeypatch):
    """Ronde 2 nr. 7: containers met homepage.name in Portainer worden tegels (opt-in), één keer per container."""
    agen, db = await _db()
    g, _ = await _base(db)
    port = Service(group_id=g.id, name="Portainer", url="http://192.168.40.70:9000", type="portainer", config={})
    db.add_all([port, Service(group_id=g.id, name="Plex", url="https://plex.example.com/")])
    await db.commit()
    containers = [_c("jellyfin", name="Jellyfin", group="Media", href="http://192.168.40.80:8096", icon="jellyfin.png",
                     description="films"),
                  _c("plex", name="Plex", href="https://plex.example.com"),  # heeft al een tegel
                  _c("db", name="Postgres", href="javascript:alert(1)"),  # geen http: geen link, geen check
                  {"Names": ["/zonder"], "Labels": {"homepage.group": "Media"}}]  # geen naam: niets
    monkeypatch.setattr(watchers, "build", lambda svc, clients: _FakePortainer(containers))

    await watchers.watch_docker(db, None)  # staat uit
    await db.commit()
    assert not (await db.execute(select(Service).where(Service.name == "Jellyfin"))).scalars().first()

    r = await authed.put("/api/opruimen/auto", json={"npm": False, "docker": True, "archive": False})
    assert r.status_code == 200 and r.json()["docker"] is True
    await watchers.watch_docker(db, None)
    await db.commit()
    jf = (await db.execute(select(Service).where(Service.name == "Jellyfin"))).scalars().one()
    media = await db.get(Group, jf.group_id)
    assert media.name == "Media" and jf.url == "http://192.168.40.80:8096" and jf.icon == "jellyfin.png"
    assert jf.description == "films" and jf.check["type"] == "http" and jf.config["auto_docker"] == f"{port.id}/jellyfin"
    pg = (await db.execute(select(Service).where(Service.name == "Postgres"))).scalars().one()
    assert pg.url is None and not pg.check and (await db.get(Group, pg.group_id)).name == "Nieuw"
    assert len((await db.execute(select(Service).where(Service.name == "Plex"))).scalars().all()) == 1
    titles = [n.title for n in (await db.execute(select(Notification))).scalars()]
    assert "2 nieuwe tegels uit Docker-labels" in titles

    # Weggehaald: komt niet terug. Een nieuwe container wel.
    await db.delete(jf)
    await db.commit()
    containers.append(_c("sonarr", name="Sonarr", group="media", href="http://192.168.40.81:8989"))
    await watchers.watch_docker(db, None)
    await db.commit()
    names = [s.name for s in (await db.execute(select(Service).where(Service.group_id == media.id))).scalars()]
    assert names == ["Sonarr"]  # groep "media" = de bestaande groep Media
    await agen.aclose()


async def test_docker_container_weg(authed, monkeypatch):
    """Ronde 3 nr. 4: verdwijnt een container met labels, dan staat zijn tegel in Tegels opruimen (niet gewist). Is een
    omgeving offline, dan beslist het niets; komt de container terug, dan is hij weer gewoon een tegel."""
    agen, db = await _db()
    g, _ = await _base(db)
    db.add(Service(group_id=g.id, name="Portainer", url="http://192.168.40.70:9000", type="portainer", config={}))
    await db.commit()
    envs = [{"Id": 1, "Status": 1}]
    containers = [_c("jellyfin", name="Jellyfin", href="http://192.168.40.80:8096"), _c("db", name="Postgres")]
    monkeypatch.setattr(watchers, "build", lambda svc, clients: _FakePortainer(containers, envs))
    await autotegels.save(db, {"docker": True})
    await watchers.watch_docker(db, None)
    await db.commit()

    async def reasons():
        return {c["name"]: c["reason"] for c in (await authed.get("/api/opruimen")).json()["candidates"]}

    gone = containers.pop()  # Postgres weg
    envs.append({"Id": 2, "Status": 2})  # en een omgeving offline: dan niets beslissen
    await watchers.watch_docker(db, None)
    await db.commit()
    assert "Postgres" not in await reasons()
    envs.pop()
    await watchers.watch_docker(db, None)
    await db.commit()
    assert (await reasons()).get("Postgres") == "container" and "Jellyfin" not in await reasons()
    assert (await db.execute(select(Service).where(Service.name == "Postgres"))).scalars().one()  # niet gewist

    containers.append(gone)
    await watchers.watch_docker(db, None)
    await db.commit()
    db.expire_all()
    pg = (await db.execute(select(Service).where(Service.name == "Postgres"))).scalars().one()
    assert "docker_weg" not in pg.config and "Postgres" not in await reasons()
    await agen.aclose()
