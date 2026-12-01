"""ClusterForge beheert het dashboard: groepen per cluster, tegels per cluster en node, bijwerken, weghalen,
veiligheidsrem, overnemen van bestaande tegels, en een ClusterForge zonder /nodes."""

import httpx
import pytest
from sqlalchemy import select

from app import clusterforge_sync as cfs
from app.models import Group, Notification, Page, Service
from app.monitoring import integrationchecks as ic
from app.monitoring.checks import HttpClients
from app.routers import integrations as router

from .test_clusterforge import BASE, TOKEN, FakeCF, _api, _tile
from .test_integrations import _group, _svc
from .test_meldingen_onderhoud import _db

CL = {"databasecluster": "00000000-0000-0000-0000-00000000000d", "homepage": "00000000-0000-0000-0000-00000000000h"}


def _node(i, host, cluster=None, **kw):
    n = {"id": f"00000000-0000-0000-0000-0000000000{i:02d}", "hostname": host, "cluster_id": CL.get(cluster),
         "cluster_slug": cluster, "cluster_name": cluster and cluster.title(), "role": "db" if cluster else "",
         "description": "", "lifecycle": "active", "primary_ip": f"192.168.113.{20 + i}", "tags": [],
         "status": "healthy", "status_label": "Gezond", "status_reason": "", "online": True, "maintenance": False,
         "updates": 0, "updates_security": 0, "reboot_required": False,
         "proxmox": {"host": "pve50", "vmid": 100 + i, "type": "lxc", "name": host},
         "url": f"{BASE}/nodes/detail?id=n{i}"}
    n.update(kw)
    return n


class FakeCFNodes(FakeCF):
    def __init__(self, with_nodes=True):
        super().__init__()
        for c in self.clusters:
            c["id"] = CL[c["slug"]]
        self.with_nodes = with_nodes
        self.nodes = [_node(1, "db1", "databasecluster"), _node(2, "db2", "databasecluster"),
                      _node(3, "hp1", "homepage"), _node(4, "hp3", "homepage", online=False, status="down",
                                                         status_label="Down", status_reason="geen heartbeat"),
                      _node(5, "losse-vm")]

    def __call__(self, req):
        if req.url.path == "/api/dashboard/v1/nodes" and self.with_nodes:
            if (req.headers.get("authorization") or "") != f"Bearer {TOKEN}":
                return httpx.Response(401, json={"message": "fout token"})
            return httpx.Response(200, json=self.nodes)
        return super().__call__(req)


@pytest.fixture
def cfn(monkeypatch):
    fake = FakeCFNodes()
    http = HttpClients(httpx.MockTransport(fake))
    monkeypatch.setattr(router, "clients", http)
    router._cache.clear()
    return fake, http


async def _state(db):
    tiles = (await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars().all()
    groups = {g.id: g.name for g in (await db.execute(select(Group))).scalars()}
    return {t.config.get(cfs.MARK): (t.name, groups[t.group_id]) for t in tiles if t.config.get(cfs.MARK)}, tiles


async def test_beheer_builds_and_keeps_the_dashboard_in_sync(authed, cfn):
    fake, http = cfn
    g = await _group(authed)
    api = await _api(authed)
    src = await _tile(authed, g, api)

    st = (await authed.get("/api/clusterforge/beheer")).json()
    assert st["service_id"] is None and st["sources"] == [{"id": src, "name": "ClusterForge"}]
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()
    assert r["result"]["added"] == 7 and r["result"]["nodes"] == 5  # 2 clusters + 5 nodes

    agen, db = await _db()
    marks, tiles = await _state(db)
    assert marks == {
        f"cluster:{CL['databasecluster']}": ("Databasecluster", "Databasecluster"),
        f"cluster:{CL['homepage']}": ("Homepage", "Homepage"),
        f"node:{fake.nodes[0]['id']}": ("db1", "Databasecluster"), f"node:{fake.nodes[1]['id']}": ("db2", "Databasecluster"),
        f"node:{fake.nodes[2]['id']}": ("hp1", "Homepage"), f"node:{fake.nodes[3]['id']}": ("hp3", "Homepage"),
        f"node:{fake.nodes[4]['id']}": ("losse-vm", "Losse nodes")}
    page = (await db.execute(select(Page).where(Page.name == "ClusterForge"))).scalar_one()
    assert {gr.page_id for gr in (await db.execute(select(Group).where(Group.name != "G"))).scalars()} == {page.id}
    hp3 = next(t for t in tiles if t.name == "hp3")
    assert hp3.api_id == api and hp3.parent_id == src and hp3.check == {"type": "api", "interval": 60}
    assert hp3.url == f"{BASE}/nodes/detail?id=n4" and hp3.description == "db · 192.168.113.24"
    # De check van een node: rood als hij offline is, groen in onderhoud.
    out = await ic.check_api(db, hp3, {"type": "api"}, http)
    assert not out.ok and "hp3: Down" in out.error and "geen heartbeat" in out.error
    db1 = next(t for t in tiles if t.name == "db1")
    assert (await ic.check_api(db, db1, {"type": "api"}, http)).ok
    fake.nodes[3]["maintenance"] = True
    assert (await ic.check_api(db, hp3, {"type": "api"}, http)).ok
    db1_id, hp3_id = db1.id, hp3.id
    await db.close()

    w = (await authed.get("/api/widgets")).json()
    f = {x["label"]: x for x in w[str(db1_id)]["fields"]}
    assert f["IP"]["value"] == "192.168.113.21" and f["online"]["value"] == "ja"
    d = (await authed.get(f"/api/services/{hp3_id}/integration")).json()
    assert d["sections"][0]["title"] == "hp3" and d["sections"][0]["href"].endswith("id=n4")

    # Een eigen icoon en een eigen tegel in een beheerde groep blijven.
    agen, db = await _db()
    db1 = await db.get(Service, db1_id)
    db1.icon = "mariadb.png"
    gid = db1.group_id
    await db.commit()
    await db.close()
    own = await _svc(authed, gid, "link", "https://pma.jbogaert.be", name="phpMyAdmin")

    # ClusterForge verandert: db2 weg, nieuwe node db3, hp1 naar het databasecluster, cluster hernoemd,
    # het homepage-cluster weg (met zijn laatste node hp3).
    fake.nodes = [fake.nodes[0], _node(6, "db3", "databasecluster"), {**fake.nodes[2], "cluster_id": CL["databasecluster"]},
                  fake.nodes[4]]
    fake.clusters = [{**fake.clusters[0], "name": "DB-cluster"}]
    agen, db = await _db()
    r = await cfs.sync(db, http)
    await db.commit()
    assert (r["added"], r["removed"], r["held"]) == (1, 3, 0)  # db3 nieuw; db2, hp3 en cluster homepage weg
    # Ronde 8 nr. 4: welke, in het resultaat en in de melding.
    assert r["added_names"] == ["db3"] and r["removed_names"] == ["db2", "Homepage", "hp3"]
    note = (await db.execute(select(Notification).where(Notification.source == "clusterforge")
                             .order_by(Notification.id.desc()))).scalars().first()
    assert note.body == "Nieuw: db3\nWeg: db2, Homepage, hp3"
    marks, tiles = await _state(db)
    assert sorted(n for n, _ in marks.values()) == ["DB-cluster", "db1", "db3", "hp1", "losse-vm"]
    assert {g for _, g in marks.values()} == {"DB-cluster", "Losse nodes"}
    assert (await db.get(Service, db1_id)).icon == "mariadb.png"
    assert await db.get(Service, own) is not None
    assert (await db.execute(select(Group).where(Group.name == "Homepage"))).scalar_one_or_none() is None
    await db.close()

    # Veiligheidsrem: alles weg in één keer (bv. token beperkt) → de worker laat ze staan, met de hand gaat het wel.
    fake.clusters, fake.nodes = [], []
    agen, db = await _db()
    r = await cfs.sync(db, http)
    await db.commit()
    assert r["removed"] == 0 and r["held"] == 5
    # Ronde 7 nr. 2: welke tegels, gesorteerd, ook in het beheer en in de melding.
    assert len(r["held_names"]) == 5 and r["held_names"] == sorted(r["held_names"], key=str.lower)
    note = (await db.execute(select(Notification).where(Notification.push_key == "clusterforge-rem"))).scalars().first()
    assert r["held_names"][0] in note.body
    await db.close()
    assert (await authed.get("/api/clusterforge/beheer")).json()["last"]["held_names"] == r["held_names"]
    r = (await authed.post("/api/clusterforge/beheer/sync", json={"force": True})).json()
    assert r["removed"] == 5
    st = (await authed.get("/api/clusterforge/beheer")).json()
    assert st["managed"] == 0 and st["last"]["removed"] == 5


async def test_without_nodes_endpoint_and_adopting_imported_tiles(authed, monkeypatch):
    fake = FakeCFNodes(with_nodes=False)
    http = HttpClients(httpx.MockTransport(fake))
    monkeypatch.setattr(router, "clients", http)
    router._cache.clear()
    g = await _group(authed)
    src = await _svc(authed, g, "clusterforge", BASE, secrets={"token": TOKEN}, name="CF")
    # Eerder met "tegels per cluster" gemaakt: die tegel wordt overgenomen, niet verdubbeld.
    assert (await authed.post(f"/api/services/{src}/clusterforge/import",
                              json={"group_id": g, "clusters": ["homepage"]})).json() == {"added": 1}
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()["result"]
    assert r["nodes"] is None and r["added"] == 1 and r["changed"] == 1
    agen, db = await _db()
    marks, tiles = await _state(db)
    assert len(tiles) == 3 and sorted(n for n, _ in marks.values()) == ["Databasecluster", "Homepage"]
    hp = next(t for t in tiles if t.name == "Homepage")
    assert hp.config == {"url": BASE, "cluster": "homepage", cfs.MARK: f"cluster:{CL['homepage']}",
                         cfs.CF_TAGS: ["clusterforge", "homepage", "prod"]} and hp.secrets
    await db.close()
    st = (await authed.get("/api/clusterforge/beheer")).json()
    assert st["last"]["nodes"] is None and st["sources"] == [{"id": src, "name": "CF"}]

    # Fout token: niets verandert, de fout staat bij het beheer.
    agen, db = await _db()
    from app.security import encrypt_json
    (await db.get(Service, src)).secrets = encrypt_json({"token": "cfa_fout"})
    await db.commit()
    r = await cfs.sync(db, http)
    await db.commit()
    assert "401" in r["error"]
    assert len((await _state(db))[1]) == 3
    await db.close()

    # Uitzetten: de tegels blijven, de worker doet niets meer.
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": None})).json()["result"] is None
    agen, db = await _db()
    assert (await cfs.sync(db, http)) == {"skipped": True}
    await db.close()
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": hp.id})).status_code == 400


async def test_sync_mislukt_in_aandacht(authed, monkeypatch):
    """Ronde 2 nr. 8: lukt de sync een uur niet, dan staat dat in Aandacht, met de fout en wanneer het laatst lukte."""
    from datetime import datetime, timedelta, timezone

    from app.models import AppState
    from app.security import encrypt_json

    fake = FakeCFNodes(with_nodes=False)
    http = HttpClients(httpx.MockTransport(fake))
    monkeypatch.setattr(router, "clients", http)
    router._cache.clear()
    g = await _group(authed)
    src = await _svc(authed, g, "clusterforge", BASE, secrets={"token": TOKEN}, name="CF")
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()["result"]["error"] is None

    async def items():
        return [i for i in (await authed.get("/api/attention")).json()["items"] if i["key"] == "cf-sync"]

    agen, db = await _db()
    (await db.get(Service, src)).secrets = encrypt_json({"token": "cfa_fout"})
    await db.commit()
    for _ in range(2):  # twee rondes: "sinds" blijft de eerste fout
        await cfs.sync(db, http)
        await db.commit()
    st = await db.get(AppState, cfs.STATE_KEY)
    first = st.value["failing_since"]
    assert st.value["last_ok"] < first
    assert await items() == []  # nog geen uur

    # Een uur later: in Aandacht, met de fout en wanneer het laatst lukte.
    st.value = {**st.value, "failing_since": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()}
    await db.commit()
    got = await items()
    assert len(got) == 1 and got[0]["level"] == "warn" and got[0]["area"] == "integraties"
    assert "2 uur" in got[0]["title"] and "401" in got[0]["text"] and "Laatst gelukt" in got[0]["text"]
    assert got[0]["fix"] == {"window": "detail", "service_id": src}

    # Weer goed: weg uit Aandacht.
    (await db.get(Service, src)).secrets = encrypt_json({"token": TOKEN})
    await db.commit()
    assert (await cfs.sync(db, http))["error"] is None
    await db.commit()
    assert "failing_since" not in (await db.get(AppState, cfs.STATE_KEY)).value
    assert await items() == []
    await db.close()


async def test_nodes_in_aandacht(authed, cfn):
    """Ronde 3 nr. 5: nodes met beveiligingsupdates of een herstart nodig, één punt per cluster in Aandacht."""
    fake, http = cfn
    for n in fake.nodes:
        if n["hostname"] == "db2":
            n["updates_security"] = 2
        if n["hostname"] == "db1":
            n["reboot_required"] = True
            n["updates_security"] = 1
        if n["hostname"] == "hp1":
            n["reboot_required"] = True
        if n["hostname"] == "losse-vm":
            n.update(updates_security=4, maintenance=True)  # in onderhoud: telt niet
    g = await _group(authed)
    src = await _svc(authed, g, "clusterforge", BASE, secrets={"token": TOKEN}, name="CF")
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()["result"]["error"] is None

    items = {i["key"]: i for i in (await authed.get("/api/attention")).json()["items"] if i["key"].startswith("cf-nodes")}
    db_ = items[f"cf-nodes:{CL['databasecluster']}"]
    assert db_["title"] == "Databasecluster: 2 met beveiligingsupdates en 1 met een herstart nodig"
    assert db_["text"].startswith("db1 (1 beveiliging, herstart), db2 (2 beveiliging)") and db_["area"] == "updates"
    hp = items[f"cf-nodes:{CL['homepage']}"]
    assert hp["title"] == "Homepage: 1 met een herstart nodig"
    agen, db = await _db()
    marks, tiles = await _state(db)
    cluster_tile = next(t.id for t in tiles if t.config.get(cfs.MARK) == f"cluster:{CL['homepage']}")
    await db.close()
    assert hp["fix"] == {"window": "detail", "service_id": cluster_tile}
    assert len(items) == 2  # losse-vm in onderhoud: niet

    # Alles bijgewerkt: weg.
    for n in fake.nodes:
        n.update(updates_security=0, reboot_required=False)
    agen, db = await _db()
    await cfs.sync(db, http)
    await db.commit()
    await db.close()
    assert not [i for i in (await authed.get("/api/attention")).json()["items"] if i["key"].startswith("cf-nodes")]


async def test_token_testen(authed, cfn):
    """Ronde 4 nr. 8: welke clusters het token ziet en of /nodes werkt. Verandert niets."""
    fake, _ = cfn
    g = await _group(authed)
    src = await _svc(authed, g, "clusterforge", BASE, secrets={"token": TOKEN}, name="CF")
    assert (await authed.post("/api/clusterforge/beheer/test", json={})).status_code == 400  # beheer staat uit
    r = (await authed.post("/api/clusterforge/beheer/test", json={"service_id": src})).json()
    assert r["ok"] and r["clusters"] == sorted(c["name"] for c in fake.clusters) and r["nodes"] == 5
    assert r["nodes_error"] is None
    agen, db = await _db()
    assert len((await db.execute(select(Service))).scalars().all()) == 1  # geen tegels gemaakt
    await agen.aclose()

    fake.with_nodes = False
    router._cache.clear()
    r = (await authed.post("/api/clusterforge/beheer/test", json={"service_id": src})).json()
    assert r["ok"] and r["nodes"] is None and "nodes" in r["nodes_error"]

    bad = await _svc(authed, g, "clusterforge", BASE, secrets={"token": "fout"}, name="CF2")
    router._cache.clear()
    r = (await authed.post("/api/clusterforge/beheer/test", json={"service_id": bad})).json()
    assert r["ok"] is False and r["status"] == 401 and r["error"]


async def test_onderhoud_uit_clusterforge(authed, cfn):
    """Ronde 5 nr. 2: een node in onderhoud in ClusterForge = zijn tegel in onderhoud, en weer uit als het stopt. Geen
    versie of "bijgewerkt" daarvoor. Eigen onderhoud blijft van jou."""
    from datetime import datetime, timedelta, timezone

    fake, http = cfn
    fake.nodes[0]["maintenance"] = True  # db1 al in onderhoud bij het aanzetten
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()["result"]["added"] == 7

    async def tiles():
        agen, db = await _db()
        out = {t.name: t for t in (await db.execute(select(Service).where(Service.type == "clusterforge"))).scalars()}
        await agen.aclose()
        return out

    def until(t):
        u = t.maintenance_until
        return u.replace(tzinfo=timezone.utc) if u is not None and u.tzinfo is None else u

    now = datetime.now(timezone.utc)
    t = await tiles()
    assert until(t["db1"]) > now + timedelta(minutes=50) and t["db1"].config.get(cfs.CF_ONDERHOUD)
    assert t["db2"].maintenance_until is None

    # db2 gaat in onderhoud, db1 komt eruit. Geen wijziging aan de indeling.
    fake.nodes[0]["maintenance"], fake.nodes[1]["maintenance"] = False, True
    router._cache.clear()
    r = (await authed.post("/api/clusterforge/beheer/sync", json={})).json()
    assert r["onderhoud"] == 2 and r["changed"] == 0 and r["added"] == 0
    t = await tiles()
    assert t["db1"].maintenance_until is None and cfs.CF_ONDERHOUD not in t["db1"].config
    assert until(t["db2"]) > now

    # Nog eens: verlengd, telt niet opnieuw.
    router._cache.clear()
    assert (await authed.post("/api/clusterforge/beheer/sync", json={})).json()["onderhoud"] == 0

    # Eigen onderhoud op hp1 (langer): ClusterForge zet hp1 in en uit onderhoud, het jouwe blijft staan.
    mine = (now + timedelta(days=2)).replace(microsecond=0)
    agen, db = await _db()
    (await db.get(Service, t["hp1"].id)).maintenance_until = mine
    await db.commit()
    await agen.aclose()
    fake.nodes[2]["maintenance"] = True
    router._cache.clear()
    await authed.post("/api/clusterforge/beheer/sync", json={})
    fake.nodes[2]["maintenance"] = False
    router._cache.clear()
    await authed.post("/api/clusterforge/beheer/sync", json={})
    assert until((await tiles())["hp1"]) == mine

    # Jij verandert het onderhoud dat ClusterForge zette: vanaf dan van jou, ook als ClusterForge het stopt.
    agen, db = await _db()
    (await db.get(Service, t["db2"].id)).maintenance_until = mine
    await db.commit()
    await agen.aclose()
    fake.nodes[1]["maintenance"] = False
    router._cache.clear()
    await authed.post("/api/clusterforge/beheer/sync", json={})
    db2 = (await tiles())["db2"]
    assert until(db2) == mine and cfs.CF_ONDERHOUD not in db2.config


def test_onderhoud_eenheid():
    from datetime import datetime, timezone

    now = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
    s = Service(name="x", config={"node": "1"})
    assert cfs.maintenance(s, False, now) is False and s.maintenance_until is None
    assert cfs.maintenance(s, True, now) is True and s.config[cfs.CF_ONDERHOUD] == s.maintenance_until.isoformat()
    assert cfs.maintenance(s, True, now) is False  # verlengd
    assert cfs.maintenance(s, False, now) is True and s.maintenance_until is None and s.config == {"node": "1"}


async def test_token_testen_in_api_beheer(authed, cfn):
    """Ronde 6 nr. 3: dezelfde test voor een API van soort ClusterForge, ook zonder beheer of tegel."""
    fake, _ = cfn
    api = await _api(authed)
    r = (await authed.post("/api/clusterforge/beheer/test", json={"api_id": api})).json()
    assert r["ok"] and r["nodes"] == 5 and len(r["clusters"]) == len(fake.clusters)
    bad = await _api(authed, token="fout")
    router._cache.clear()
    r = (await authed.post("/api/clusterforge/beheer/test", json={"api_id": bad})).json()
    assert r["ok"] is False and r["status"] == 401
    other = await authed.post("/api/apis", json={"name": "x", "category": "Monitoring", "kind": "rest",
                                                 "url": "http://192.0.2.1", "config": {}, "secrets": {}})
    assert (await authed.post("/api/clusterforge/beheer/test", json={"api_id": other.json()["id"]})).status_code == 400
    assert (await authed.post("/api/clusterforge/beheer/test", json={"api_id": 99999})).status_code == 400


async def test_kritiek_voor_ntfy(authed, cfn):
    """Ronde 7 nr. 5: het beheer zet "kritiek" op clustertegels (of ook nodes), en haalt alleen weg wat het zelf zette.
    Geen versie of "bijgewerkt" daarvoor."""
    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src, "kritiek": "clusters"})).json()
    assert r["result"]["added"] == 7
    assert (await authed.get("/api/clusterforge/beheer")).json()["kritiek"] == "clusters"
    assert (await authed.put("/api/clusterforge/beheer", json={"service_id": src, "kritiek": "x"})).status_code == 422

    async def crit():
        agen, db = await _db()
        out = {t.name: t.config for t in (await db.execute(select(Service).where(Service.type == "clusterforge")))
               .scalars() if t.config.get(cfs.MARK)}
        await agen.aclose()
        return {n for n, c in out.items() if c.get("kritiek")}, out

    on, _ = await crit()
    assert on == {"Databasecluster", "Homepage"}
    # db1 noem je zelf kritiek (in Instellingen → ntfy): dat blijft, wat het beheer ook kiest.
    agen, db = await _db()
    t = (await db.execute(select(Service).where(Service.name == "db1"))).scalar_one()
    t.config = {**t.config, "kritiek": True}
    await db.commit()
    await agen.aclose()
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src, "kritiek": "alles"})).json()["result"]
    assert r["changed"] == 0 and r["added"] == 0
    on, _ = await crit()
    assert len(on) == 7
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src, "kritiek": ""})).json()["result"]
    assert r["changed"] == 0
    on, _ = await crit()
    assert on == {"db1"}


def test_failover_eenheid():
    """Ronde 9 nr. 6: een VIP die naar een andere node gaat."""
    cl = [{"id": "a", "name": "DB", "vip": "10.0.0.1", "vip_owner": "db1"},
          {"id": "b", "name": "Web", "vip": "10.0.0.2", "vip_owner": ""},
          {"id": "c", "name": "Zonder VIP", "vip": "", "vip_owner": ""}]
    now, moved = cfs.failovers({}, cl)
    assert now == {"a": "db1"} and moved == []  # de eerste keer: alleen onthouden
    cl[0]["vip_owner"] = ""
    now, moved = cfs.failovers(now, cl)
    assert now == {"a": "db1"} and moved == []  # even geen node: een storing, geen failover
    cl[0]["vip_owner"] = "db2"
    now, moved = cfs.failovers(now, cl)
    assert now == {"a": "db2"}
    assert moved == [{"cluster": "a", "slug": "a", "name": "DB", "vip": "10.0.0.1", "van": "db1", "naar": "db2"}]
    assert cfs.failovers(now, cl)[1] == []  # niet twee keer


async def test_failover_melding(authed, cfn):
    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    r = (await authed.put("/api/clusterforge/beheer", json={"service_id": src})).json()["result"]
    assert r["failovers"] == []
    fake.clusters[0]["vip_owner"] = "db2"
    agen, db = await _db()
    r = await cfs.sync(db, http)
    await db.commit()
    assert [(m["van"], m["naar"]) for m in r["failovers"]] == [("db1", "db2")]
    n = (await db.execute(select(Notification).where(Notification.title.like("%failover%")))).scalar_one()
    assert n.title == f"ClusterForge {fake.clusters[0]['name']}: failover naar db2" and n.level == "warn"
    tile = (await db.execute(select(Service).where(Service.name == fake.clusters[0]["name"]))).scalar_one()
    assert n.service_id == tile.id and "van db1 naar db2" in n.body
    # Een tweede ronde zonder wissel: geen nieuwe melding.
    r = await cfs.sync(db, http)
    await db.commit()
    assert r["failovers"] == []
    # Ronde 10 nr. 4: de wissel staat in het mini dashboard van de clustertegel.
    from app.routers.integrations import _extra_sections
    [sec] = await _extra_sections(db, tile)
    assert sec["title"] == "laatste failovers"
    assert [[c["v"] for c in row[1:]] for row in sec["rows"]] == [[fake.clusters[0]["vip"], "db1", "db2"]]
    await agen.aclose()


def test_failover_logboek():
    log = None
    for i in range(60):
        log = cfs.log_failovers(log, [{"cluster": "7", "slug": "db", "vip": "v", "van": f"n{i}", "naar": f"n{i + 1}"}],
                                f"2026-11-30T10:{i % 60:02d}:00+00:00")
    assert len(log) == cfs.FAILOVER_LOG and log[0]["van"] == "n59"
    sec = cfs.failover_section(log, "db")
    assert len(sec["rows"]) == cfs.FAILOVER_SHOWN and sec["rows"][0][3] == {"v": "n60", "level": "warn"}
    assert cfs.failover_section(log, "7")["rows"] == sec["rows"]  # op id of slug
    assert cfs.failover_section(log, "ander")["rows"] == []
    assert cfs.failover_section(None, "db")["empty"]


async def test_vip_blijft_wisselen_in_aandacht(authed, cfn):
    """Ronde 11 nr. 5: drie failovers van hetzelfde cluster in 24 uur staan in Aandacht."""
    from datetime import datetime, timedelta, timezone

    from app import attention
    from app.models import AppState

    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    await authed.put("/api/clusterforge/beheer", json={"service_id": src})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    st = await db.get(AppState, cfs.STATE_KEY)
    cid = str(fake.clusters[0].get("id") or fake.clusters[0].get("slug"))
    move = {"cluster": cid, "slug": cid, "name": "DB", "vip": "10.0.0.1"}
    log = [{**move, "van": "db1", "naar": "db2", "at": (now - timedelta(hours=2)).isoformat()},
           {**move, "van": "db2", "naar": "db1", "at": (now - timedelta(hours=5)).isoformat()},
           {**move, "van": "db1", "naar": "db2", "at": (now - timedelta(hours=30)).isoformat()}]
    st.value = {**st.value, "failover_log": log}
    await db.commit()
    assert await attention.clusterforge_failovers(db, now, {}) == []  # maar twee in 24 uur
    st.value = {**st.value, "failover_log": [{**move, "van": "db2", "naar": "db1", "at": now.isoformat()}, *log]}
    await db.commit()
    [it] = await attention.clusterforge_failovers(db, now, {})
    assert it["title"] == "VIP van DB wisselde 3 keer in 24 uur" and "db1, db2" in it["text"]
    tile = (await db.execute(select(Service).where(Service.name == fake.clusters[0]["name"]))).scalar_one()
    assert it["fix"]["service_id"] == tile.id
    await agen.aclose()


async def test_soc_verhoogd_in_aandacht(authed, cfn):
    """Ronde 13 nr. 3: een verhoogd of kritiek beveiligingsniveau in ClusterForge staat in Aandacht; waakzaam niet."""
    from datetime import datetime, timezone

    from app import attention
    from app.models import AppState

    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    await authed.put("/api/clusterforge/beheer", json={"service_id": src})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    assert (await cfs.sync(db, http))["error"] is None
    await db.commit()
    soc = (await db.get(AppState, cfs.STATE_KEY)).value["soc"]
    assert soc["level"] == "waakzaam" and soc["label"] == "Waakzaam" and soc["url"].endswith("/soc")
    assert await attention.clusterforge_soc(db, now, {}) == []

    fake.soc.update(ok=False, level="verhoogd", level_label="Verhoogd", reason="brute force op db1")
    assert (await cfs.sync(db, http))["error"] is None
    await db.commit()
    [it] = await attention.clusterforge_soc(db, now, {})
    assert it["level"] == "warn" and it["area"] == "beveiliging"
    assert it["title"] == "Beveiliging in ClusterForge: Verhoogd" and "brute force op db1" in it["text"]
    assert it["fix"] == {"window": "detail", "service_id": src}

    fake.soc.update(level="kritiek", level_label="Kritiek")
    await cfs.sync(db, http)
    await db.commit()
    [it] = await attention.clusterforge_soc(db, now, {})
    assert it["level"] == "err"
    await agen.aclose()


async def test_soc_melding_bij_wijziging(authed, cfn):
    """Ronde 14 nr. 7: een melding als het SOC-niveau stijgt of daalt; kritiek (en terug) ook op de gsm."""
    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    await authed.put("/api/clusterforge/beheer", json={"service_id": src})
    agen, db = await _db()

    async def soc_meldingen():
        q = select(Notification).where(Notification.source == "clusterforge", Notification.title.like("%beveiliging%"))
        return (await db.execute(q.order_by(Notification.id))).scalars().all()

    await cfs.sync(db, http)  # waakzaam: rustig, geen melding
    await db.commit()
    assert await soc_meldingen() == []
    fake.soc.update(level="verhoogd", level_label="Verhoogd", reason="brute force op db1")
    await cfs.sync(db, http)
    await cfs.sync(db, http)  # zelfde niveau: niet nog eens
    fake.soc.update(level="kritiek", level_label="Kritiek", reason="ban-lijst vol")
    await cfs.sync(db, http)
    fake.soc.update(level="waakzaam", level_label="Waakzaam", reason="")
    await cfs.sync(db, http)
    await db.commit()
    got = [(n.title, n.level, n.pushed_at is None, n.recovers) for n in await soc_meldingen()]
    assert got == [("ClusterForge: beveiliging Verhoogd", "warn", False, None),
                   ("ClusterForge: beveiliging Kritiek", "err", True, None),
                   ("ClusterForge: beveiliging terug naar Waakzaam", "ok", True, "err")]
    assert all(n.service_id == src for n in await soc_meldingen())
    await agen.aclose()


async def test_onbeschermde_nodes_in_aandacht(authed, cfn):
    """Ronde 15 nr. 6: nodes zonder bescherming (SOC: nodes_unprotected) staan in Aandacht."""
    from datetime import datetime, timezone

    from app import attention

    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    await authed.put("/api/clusterforge/beheer", json={"service_id": src})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    await cfs.sync(db, http)  # FakeCF: 1 node onbeschermd, 5/6 beschermd
    await db.commit()
    [it] = await attention.clusterforge_unprotected(db, now, {})
    assert it["title"] == "1 node zonder bescherming in ClusterForge" and "5/6" in it["text"]
    assert it["level"] == "warn" and it["fix"] == {"window": "detail", "service_id": src}
    fake.soc.update(nodes_unprotected=0, protected="6/6")
    await cfs.sync(db, http)
    await db.commit()
    assert await attention.clusterforge_unprotected(db, now, {}) == []
    await agen.aclose()


async def test_open_incidenten_in_aandacht(authed, cfn):
    """Ronde 16 nr. 3: een cluster met een open incident van niveau hoog of kritiek staat in Aandacht."""
    from datetime import datetime, timezone

    from app import attention

    fake, http = cfn
    g = await _group(authed)
    src = await _tile(authed, g, await _api(authed))
    await authed.put("/api/clusterforge/beheer", json={"service_id": src})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    await cfs.sync(db, http)  # FakeCF: homepage heeft 1 open incident van niveau high
    await db.commit()
    [it] = await attention.clusterforge_incidents(db, now, {})
    assert it["title"] == "Homepage: 1 open incident (hoog)" and it["level"] == "err"
    tile = (await db.execute(select(Service).where(Service.name == "Homepage", Service.type == "clusterforge"))).scalars()
    assert it["fix"]["service_id"] in {s.id for s in tile} | {src}
    for c in fake.clusters:
        c.update(incidents_open=2, incidents_worst="low")
    await cfs.sync(db, http)
    await db.commit()
    assert await attention.clusterforge_incidents(db, now, {}) == []
    await agen.aclose()


def test_incident_attention():
    rows = cfs.incident_attention([{"id": "a", "name": "B", "incidents_open": 3, "incidents_worst": "critical"},
                                   {"id": "b", "name": "a", "incidents_open": 1, "incidents_worst": "high"},
                                   {"id": "c", "name": "c", "incidents_open": "x", "incidents_worst": "critical"},
                                   {"id": "d", "name": "d", "incidents_open": 0, "incidents_worst": "critical"}])
    assert [(r["name"], r["open"], r["worst"]) for r in rows] == [("a", 1, "high"), ("B", 3, "critical")]
