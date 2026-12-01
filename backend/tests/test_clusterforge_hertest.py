"""Hertest van de open punten van 23/11 (H6, H7, H11/H15, H20, dubbels met dezelfde cf_key) op tegels zoals ze op de
live homepage staan: gemaakt door oudere versies van de sync, met of zonder cf_name/cf_api."""

import httpx
from sqlalchemy import select

from app.models import ApiConnection, Group, Service
from app.monitoring import clusterforge
from app.monitoring.checks import HttpClients
from app.security import encrypt_json

from .test_clusterforge_apps import CF, Fake, _services, _setup, layout, tile


async def _run(db, lay):
    fake = Fake()
    fake.layout = lay

    def handler(request):
        if request.url.path.startswith("/api2/"):
            return httpx.Response(401)  # de Proxmox-API antwoordt niet: de tegels blijven zoals ze zijn
        return fake(request)

    await clusterforge.run_sync(db, HttpClients(httpx.MockTransport(handler)))
    await db.commit()
    return await _services(db)


def _old(conn_id, key, app, name, href, **cfg):
    """Een tegel zoals een vorige versie van de sync hem maakte (zonder cf_name)."""
    return Service(type="clusterforge", api_id=conn_id, name=name, url=href, check={"type": "http", "interval": 60},
                   config={"managed_by": "clusterforge", "cf_key": key, "cf_api": conn_id, "app": app, **cfg})


def test_h6_302_found_krijgt_een_naam():
    # Op een IP, met een app-slug die zelf uit de paginatitel komt: dan de sleutel of de omschrijving.
    assert clusterforge.clean_name("302 Found", "http://192.168.10.203", "302-found", "truenas@npm") == "TrueNAS"
    assert clusterforge.clean_name("302 Found", "http://192.168.10.203", "192-168-10-203", "192.168.10.203@npm", "truenas · nas") == "TrueNAS"
    assert clusterforge.clean_name("302 Found", "http://192.168.10.203:81", "", "192.168.10.203@npm") == "192.168.10.203:81"
    assert clusterforge.clean_name("Moved Permanently", None, "truenas", "truenas@npm") == "TrueNAS"


async def test_h6_bestaande_tegel_302_found_hernoemd(client):
    agen, db, conn = await _setup()
    g = (await db.execute(select(Group))).scalars().first()
    svc = _old(conn.id, "truenas@npm", "302-found", "302 Found", "http://192.168.10.203")
    svc.group_id = g.id
    db.add(svc)
    await db.commit()
    s = await _run(db, layout(("Infrastructuur", tile("truenas@npm", "302-found", "302 Found", "nas.png", "http://192.168.10.203"))))
    assert "302 Found" not in s and s["TrueNAS"].config["cf_name"] == "TrueNAS"
    await agen.aclose()


def test_h7_authentik_via_npm_met_andere_slug_en_host():
    lay = layout(("Infra", tile("authentik@cluster", "authentik", "Authentik (Authentik)", "authentik.png", "http://192.168.113.170:9000")),
                 ("Overig", tile("auth@npm", "auth", "Authentik (npm)", "authentik.png", "https://auth.jbogaert.be")),
                 ("Media", tile("wp@a", "wordpress", "Wordpress", "w.png", "https://blog1.jbogaert.be")),
                 ("Media", tile("wp@b", "wordpress", "Wordpress", "w.png", "https://blog2.jbogaert.be")))
    out = {o["key"]: o for o in clusterforge.prepare(lay)}
    assert set(out) == {"authentik@cluster", "wp@a", "wp@b"}  # twee echte instanties blijven twee
    assert out["authentik@cluster"]["name"] == "Authentik"
    assert out["authentik@cluster"]["href"] == "https://auth.jbogaert.be"  # klikken opent de naam


async def test_h7_bestaande_dubbel_authentik_wordt_een(client):
    agen, db, conn = await _setup()
    g = (await db.execute(select(Group))).scalars().first()
    for key, app, name, href in (("authentik@cluster", "authentik", "Authentik (Authentik)", "http://192.168.113.170:9000"),
                                 ("auth@npm", "auth", "Authentik (npm)", "https://auth.jbogaert.be")):
        svc = _old(conn.id, key, app, name, href)
        svc.group_id = g.id
        db.add(svc)
    await db.commit()
    s = await _run(db, layout(
        ("Infra", tile("authentik@cluster", "authentik", "Authentik (Authentik)", "authentik.png", "http://192.168.113.170:9000")),
        ("Overig", tile("auth@npm", "auth", "Authentik (npm)", "authentik.png", "https://auth.jbogaert.be"))))
    assert sorted(s) == ["Authentik", "Eigen tegel"]
    await agen.aclose()


async def test_h11_nodes_0_0_in_elke_vorm_weg():
    from app.integrations.clusterforge import ClusterForge

    fields = [{"key": "status", "label": "Status", "value": "Gezond", "level": "ok"},
              {"key": "nodes", "label": "Nodes", "value": "0/0"}, {"key": "n2", "label": "Nodes", "value": "0 / 0 online"},
              {"key": "n3", "label": "Nodes", "value": [0, 0]}, {"key": "n4", "label": "Nodes", "value": {"up": 0, "total": 0}},
              {"key": "n5", "label": "Nodes", "value": 0}, {"key": "cpu", "label": "CPU", "value": "18%"},
              {"key": "inc", "label": "Incidenten", "value": 0}, {"key": "n6", "label": "Nodes", "value": "2/3"}]

    def handler(request):
        return httpx.Response(200, json={"slug": "adguard", "status": "ok", "status_label": "Gezond", "fields": fields})

    c = ClusterForge(CF, {"app": "adguard"}, {"token": "cfa_test"}, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    got = [(f["label"], f["value"]) for f in await c.summary()]
    assert got == [("Status", "Gezond"), ("CPU", "18%"), ("Incidenten", 0), ("Nodes", "2/3")]


async def test_zes_dubbels_met_dezelfde_cf_key(client):
    """Proxmox-tegels van de eerste versie (api_id = de ClusterForge-API, geen cf_api), daarna overgezet naar de
    Proxmox-API, en een tweede set die ernaast kwam: na een ronde staat elke sleutel er nog één keer."""
    agen, db, conn = await _setup()
    pve = ApiConnection(name="Proxmox", kind="proxmox", url="https://192.168.0.50:8006", config={},
                        secrets=encrypt_json({"username": "u@pve!t", "password": "x"}))
    db.add(pve)
    await db.flush()
    g = (await db.execute(select(Group))).scalars().first()
    keys = ["domotica-pi@pve", "elitedeskmini@pve", "i9@pve", "ultra7plus@pve", "z2mini@pve", "proxmoxcluster@npm"]
    for k in keys:  # de oude set: type proxmox, zonder cf_api of managed_by
        db.add(Service(group_id=g.id, type="proxmox", api_id=pve.id, name=f"Proxmox VE {k}", url=f"https://{k.split('@')[0]}.jbogaert.be",
                       config={"cf_key": k, "app": "proxmox", "node": k.split("@")[0], "managed_by": "clusterforge"}))
    for k in keys:  # de nieuwe set
        svc = _old(conn.id, k, "proxmox", f"Proxmox VE {k}", f"https://{k.split('@')[0]}.jbogaert.be")
        svc.group_id = g.id
        db.add(svc)
    await db.commit()
    s = await _run(db, layout(*[("Infrastructuur", tile(k, "proxmox", f"Proxmox VE {k}", "proxmox.png",
                                                        f"https://{k.split('@')[0]}.jbogaert.be")) for k in keys]))
    per_key = {}
    for svc in (await db.execute(select(Service))).scalars().all():
        if (svc.config or {}).get("cf_key"):
            per_key.setdefault(svc.config["cf_key"], []).append(svc.id)
    assert {k: len(v) for k, v in per_key.items()} == dict.fromkeys(keys, 1)
    assert len(s) == 7
    await agen.aclose()


async def test_twee_apis_naar_dezelfde_clusterforge(client):
    """Een tweede API naar dezelfde ClusterForge (bv. teruggezet uit een back-up): niet alles twee keer."""
    agen, db, conn = await _setup()
    lay = layout(("Media", tile("plex@plex1", "plex", "Plex")))
    await _run(db, lay)
    db.add(ApiConnection(name="ClusterForge 2", kind="clusterforge", url=CF + "/", config={},
                         secrets=encrypt_json({"token": "cfa_test"})))
    await db.commit()
    lay = layout(("Media", tile("plex@plex1", "plex", "Plex")), version="v2")
    await _run(db, lay)
    names = sorted(x.name for x in (await db.execute(select(Service))).scalars().all())
    assert names == ["Eigen tegel", "Plex"]
    await agen.aclose()


async def test_h20_levende_app_niet_in_het_archief(client):
    """readarr@npm staat in het archief (sleutel veranderde vroeger), Readarr (Docker) leeft er al naast met een
    andere slug: de kopie in het archief gaat weg. Een sleutel die nu verandert (ook met een andere slug) blijft
    dezelfde tegel."""
    agen, db, conn = await _setup()
    s = await _run(db, layout(("Media", tile("readarr@npm", "readarr", "Readarr", "r.png", "https://readarr.jbogaert.be")),
                              ("Media", tile("gokapi@npm", "gokapi", "Gokapi", "g.png", "https://gokapi.jbogaert.be")),
                              ("Media", tile("sem@npm", "semaphore", "Semaphore", "s.png", "https://sem.jbogaert.be"))))
    gokapi_id = s["Gokapi"].id
    # Vroeger: readarr@npm verdween en een nieuwe tegel kwam ernaast (andere slug, ander adres).
    s = await _run(db, layout(("Media", tile("readarr@docker", "linuxserver-readarr", "Readarr (Docker)", "r.png", "http://192.168.0.160:8787")),
                              ("Media", tile("gokapi@npm", "gokapi", "Gokapi", "g.png", "https://gokapi.jbogaert.be")),
                              ("Media", tile("sem@npm", "semaphore", "Semaphore", "s.png", "https://sem.jbogaert.be")),
                              version="v2"))
    assert sorted(s) == ["Eigen tegel", "Gokapi", "Readarr", "Semaphore"]  # dezelfde tegel volgde de sleutel
    # Een tegel die al dubbel in het archief staat (oude versie): weg.
    arch = Group(page_id=(await db.get(Group, s["Eigen tegel"].group_id)).page_id, name=clusterforge.ARCHIVE,
                 position=2000, collapsed=True)
    db.add(arch)
    await db.flush()
    old = _old(conn.id, "gokapi@oud", "gokapi-old", "Gokapi", "https://gokapi.jbogaert.be", cf_weg="2026-11-23")
    old.group_id = arch.id
    db.add(old)
    await db.commit()
    s = await _run(db, layout(("Media", tile("readarr@docker", "linuxserver-readarr", "Readarr (Docker)", "r.png", "http://192.168.0.160:8787")),
                              ("Media", tile("gokapi@docker", "gokapi", "Gokapi (Docker)", "g.png", "")),
                              ("Media", tile("sem@npm", "semaphore", "Semaphore", "s.png", "https://sem.jbogaert.be")),
                              version="v3"))
    names = sorted(n for n in s)
    assert names == ["Eigen tegel", "Gokapi", "Readarr", "Semaphore"], names
    assert s["Gokapi"].id == gokapi_id and s["Gokapi"].config["cf_key"] == "gokapi@docker"
    assert all(not (v.config or {}).get("cf_weg") for v in s.values())
    await agen.aclose()
