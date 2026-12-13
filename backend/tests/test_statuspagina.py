"""Ronde 1 nr. 2: openbare statuspagina zonder login, alleen gekozen tegels en geen adressen of fouten."""

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from app.main import app
from app.models import CheckResult, Group, MaintenanceWindow, Page, Service, ServiceState
from app.routers import statuspagina

from .test_capacity import _db


async def _fill(db):
    page = Page(name="Home")
    db.add(page)
    await db.flush()
    g = Group(page_id=page.id, name="Media", position=0)
    db.add(g)
    await db.flush()
    plex = Service(group_id=g.id, name="Plex", url="http://192.168.40.50:32400", check={"type": "http"})
    nas = Service(group_id=g.id, name="NAS", url="http://192.168.40.60", check={"type": "http"},
                  maintenance_until=datetime.now(timezone.utc) + timedelta(hours=1))
    geheim = Service(group_id=g.id, name="Geheim", url="http://192.168.40.70", check={"type": "http"})
    db.add_all([plex, nas, geheim])
    await db.flush()
    now = datetime.now(timezone.utc)
    db.add_all([ServiceState(service_id=plex.id, status="down", since=now, last_error="ConnectError 192.168.40.50"),
                ServiceState(service_id=nas.id, status="up", since=now)])
    db.add_all([CheckResult(service_id=plex.id, ts=now - timedelta(minutes=m), ok=m % 2 == 0, latency_ms=5)
                for m in range(1, 11)])
    await db.commit()
    return plex.id, nas.id


async def test_statuspagina(authed):
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await anon.get("/api/openbaar/status")).status_code == 404  # staat uit
    assert (await anon.get("/api/statuspagina")).status_code == 401

    r = await authed.put("/api/statuspagina", json={"enabled": True, "title": "Thuis", "intro": "",
                                                     "tiles": [{"id": plex, "name": "Films"}, {"id": nas}, {"id": 99999}]})
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()["tiles"]] == [plex, nas]

    r = await anon.get("/api/openbaar/status")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["title"] == "Thuis" and data["overall"] == "storing" and data["down"] == 1
    by = {s["name"]: s for s in data["services"]}
    assert set(by) == {"Films", "NAS"}
    assert by["Films"]["status"] == "down" and by["Films"]["uptime_24h"] == 0.5
    assert by["Films"]["uptime_30d"] == 0.5  # ronde 8 nr. 6
    assert by["NAS"]["status"] == "onderhoud" and by["NAS"]["onderhoud_tot"]
    text = r.text
    assert "192.168" not in text and "ConnectError" not in text and "Plex" not in text and "Geheim" not in text
    await anon.aclose()
    await agen.aclose()


async def test_badges(authed):
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await anon.get(f"/api/openbaar/badge/{plex}.svg")).status_code == 404  # pagina uit
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films <b>"}]})
    r = await anon.get(f"/api/openbaar/badge/{plex}.svg")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert ">down<" in r.text and "Films &lt;b&gt;" in r.text and "<b>" not in r.text
    r = await anon.get(f"/api/openbaar/badge/{plex}/uptime.svg")
    assert r.status_code == 200 and "50%" in r.text
    # Ronde 3 nr. 2: de responstijd van het laatste uur (groen onder 500 ms).
    r = await anon.get(f"/api/openbaar/badge/{plex}/ping.svg")
    assert r.status_code == 200 and ">5 ms<" in r.text and "#3fb950" in r.text and "Films &lt;b&gt; ping" in r.text
    assert (await anon.get(f"/api/openbaar/badge/{nas}/ping.svg")).status_code == 404
    assert (await anon.get(f"/api/openbaar/badge/{nas}.svg")).status_code == 404  # niet op de pagina
    assert (await anon.get("/api/openbaar/badge/abc.svg")).status_code in (404, 422)
    await anon.aclose()
    await agen.aclose()


async def test_openbaar_begrensd(authed, monkeypatch):
    """Ronde 2 nr. 1: de routes zonder login hoogstens PER_MINUTE keer per minuut per IP."""
    statuspagina._hits.clear()
    monkeypatch.setattr(statuspagina, "PER_MINUTE", 3)
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    codes = [(await anon.get("/api/openbaar/status")).status_code for _ in range(4)]
    assert codes == [404, 404, 404, 429]  # 404: de pagina staat uit, maar het telt wel
    r = await anon.get("/api/openbaar/badge/1.svg")
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    statuspagina._hits.clear()
    assert (await anon.get("/api/openbaar/status")).status_code == 404
    await anon.aclose()


async def test_dertig_dagen_en_bericht(authed):
    """Ronde 2 nr. 4: per tegel 30 dagen (oudste eerst) en een vrij bericht bovenaan."""
    statuspagina._cache.clear()
    statuspagina._hits.clear()
    agen, db = await _db()
    plex, _ = await _fill(db)
    now = datetime.now(timezone.utc)
    db.add_all([CheckResult(service_id=plex, ts=now - timedelta(days=3), ok=False, latency_ms=5),
                CheckResult(service_id=plex, ts=now - timedelta(days=3, minutes=1), ok=True, latency_ms=5)])
    await db.commit()
    r = await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex}],
                                                     "bericht": "Zaterdag onderhoud", "bericht_niveau": "onderhoud"})
    assert r.status_code == 200 and r.json()["bericht"] == "Zaterdag onderhoud"
    data = (await authed.get("/api/openbaar/status")).json()
    assert data["bericht"] == "Zaterdag onderhoud" and data["bericht_niveau"] == "onderhoud"
    days = data["services"][0]["days"]
    # Vandaag en drie dagen terug hebben checks (vlak na middernacht UTC kan een paar minuten een dag vroeger vallen).
    assert len(days) == 30 and all(d is None for d in days[:25]) and days[-1] is not None
    assert sum(d is not None for d in days) >= 2
    assert (await authed.put("/api/statuspagina", json={"bericht_niveau": "paniek"})).status_code == 422
    await agen.aclose()


async def test_storingen_van_de_week(authed):
    """Ronde 3 nr. 3: de storingen van de laatste 7 dagen, nieuwste eerst, een lopende storing bovenaan. Alleen
    tegels op de pagina, met hun naam daar; geen foutmelding."""
    from app.models import Event

    statuspagina._cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    other = Service(group_id=(await db.get(Service, plex)).group_id, name="Geheim")
    db.add(other)
    await db.flush()
    now = datetime.now(timezone.utc)

    def hersteld(sid, days, minutes):
        end = now - timedelta(days=days)
        return Event(kind="storing", level="ok", title="Plex is weer bereikbaar", body="ConnectError 192.168.40.50",
                     service_id=sid, ts=end, data={"down_s": minutes * 60,
                                                   "down_at": (end - timedelta(minutes=minutes)).isoformat()})
    db.add_all([hersteld(plex, 1, 5), hersteld(nas, 3, 90), hersteld(plex, 10, 7), hersteld(other.id, 1, 3),
                Event(kind="storing", level="err", title="Plex is down", service_id=plex, ts=now, data={"down": True})])
    await db.commit()
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films"}, {"id": nas}]})
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    r = await anon.get("/api/openbaar/status")
    got = r.json()["storingen"]
    assert [(x["name"], x["tot"] is None, x["duur_s"]) for x in got][1:] == [("Films", False, 300), ("NAS", False, 5400)]
    assert got[0]["name"] == "Films" and got[0]["tot"] is None  # loopt nog (Plex is nu down)
    assert "192.168" not in r.text and "Geheim" not in r.text and "ConnectError" not in r.text
    await anon.aclose()
    await agen.aclose()


async def test_feed(authed):
    """Ronde 4 nr. 5: de storingen en het bericht als Atom-feed. Zelfde regels als de pagina: uit = 404, alleen de
    gekozen tegels met hun naam daar, geen adressen of fouten."""
    import xml.etree.ElementTree as ET

    from app.models import Event

    statuspagina._cache.clear()
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await anon.get("/api/openbaar/status.atom")).status_code == 404
    agen, db = await _db()
    plex, nas = await _fill(db)
    end = datetime.now(timezone.utc) - timedelta(hours=2)
    db.add(Event(kind="storing", level="ok", title="NAS is weer bereikbaar", body="ConnectError 192.168.40.60",
                 service_id=nas, ts=end, data={"down_s": 4000, "down_at": (end - timedelta(seconds=4000)).isoformat()}))
    await db.commit()
    await authed.put("/api/statuspagina", json={"enabled": True, "title": "Thuis & co", "bericht": "Onderhoud <zaterdag>",
                                                "bericht_niveau": "onderhoud",
                                                "tiles": [{"id": plex, "name": "Films"}, {"id": nas}]})
    r = await anon.get("/api/openbaar/status.atom")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/atom+xml")
    assert "192.168" not in r.text and "ConnectError" not in r.text and "Geheim" not in r.text
    ns = {"a": "http://www.w3.org/2005/Atom"}
    feed = ET.fromstring(r.content)
    assert feed.find("a:title", ns).text == "Thuis & co"
    entries = {e.find("a:title", ns).text: e for e in feed.findall("a:entry", ns)}
    assert set(entries) == {"Films: storing (bezig)", "NAS: storing", "Onderhoud: Onderhoud <zaterdag>"}
    assert "1 u 6 min" in entries["NAS: storing"].find("a:content", ns).text
    ids = [e.find("a:id", ns).text for e in entries.values()]
    assert len(set(ids)) == 3 and all(i.startswith("http://test/status#") for i in ids)
    # Een tweede keer: dezelfde ids (een feedlezer toont niets dubbel).
    statuspagina._cache.clear()
    again = ET.fromstring((await anon.get("/api/openbaar/status.atom")).content)
    assert sorted(e.find("a:id", ns).text for e in again.findall("a:entry", ns)) == sorted(ids)
    await anon.aclose()
    await agen.aclose()


async def test_secties(authed):
    """Ronde 5 nr. 6: een sectie per tegel; leeg = geen sectie. Blijft bewaard, en staat in wat de pagina krijgt."""
    statuspagina._cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    await agen.aclose()
    r = await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [
        {"id": plex, "name": "Films", "sectie": " Media "}, {"id": nas, "sectie": ""}]})
    assert r.status_code == 200
    assert r.json()["tiles"] == [{"id": plex, "name": "Films", "sectie": "Media"}, {"id": nas, "name": ""}]
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    got = (await anon.get("/api/openbaar/status")).json()["services"]
    assert [(s["name"], s["sectie"]) for s in got] == [("Films", "Media"), ("NAS", "")]
    assert (await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "sectie": "x" * 61}]})
            ).status_code == 422
    await anon.aclose()


async def test_openbaar_niet_in_zoekmachines(authed):
    """Ronde 5 nr. 7: elke openbare route zegt noindex en zet geen cookie; /status mag in zoekmachines als je het
    aanzet (de pagina leest indexeren)."""
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    agen, db = await _db()
    plex, _ = await _fill(db)
    await agen.aclose()
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex}]})
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    paths = ["/api/openbaar/status", "/api/openbaar/status.atom", f"/api/openbaar/badge/{plex}.svg",
             f"/api/openbaar/badge/{plex}/uptime.svg", f"/api/openbaar/badge/{plex}/ping.svg", "/api/openbaar/badge/999.svg"]
    for p in paths:
        r = await anon.get(p)
        assert r.status_code in (200, 404), p
        assert r.headers.get("x-robots-tag") == "noindex, nofollow", p
        assert "set-cookie" not in r.headers, p
    assert (await anon.get("/api/openbaar/status")).json()["indexeren"] is False
    await authed.put("/api/statuspagina", json={"enabled": True, "indexeren": True, "tiles": [{"id": plex}]})
    assert (await anon.get("/api/openbaar/status")).json()["indexeren"] is True
    # Ronde 6 nr. 10: ook de rest van de API (en de loginvragen) nooit in zoekmachines.
    assert (await authed.get("/api/layout")).headers.get("x-robots-tag") == "noindex, nofollow"
    assert (await anon.get("/api/auth/state")).headers.get("x-robots-tag") == "noindex, nofollow"
    await anon.aclose()


async def test_onderhoud_uit_clusterforge_zonder_eindtijd(authed):
    """Ronde 6 nr. 1: onderhoud dat ClusterForge zette (#128) schuift elke ronde een uur op; de pagina toont dan
    "onderhoud" zonder die schuivende eindtijd. Eigen onderhoud wel met eindtijd."""
    from app.models import Service

    statuspagina._cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)  # nas staat in (eigen) onderhoud
    s = await db.get(Service, plex)
    s.maintenance_until = datetime.now(timezone.utc) + timedelta(hours=1)
    s.config = {**(s.config or {}), "cf_onderhoud": s.maintenance_until.isoformat()}
    await db.commit()
    await agen.aclose()
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex}, {"id": nas}]})
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    got = {x["name"]: x for x in (await anon.get("/api/openbaar/status")).json()["services"]}
    assert got["Plex"]["status"] == "onderhoud" and got["Plex"]["onderhoud_tot"] is None
    assert got["NAS"]["status"] == "onderhoud" and got["NAS"]["onderhoud_tot"]
    await anon.aclose()


async def test_uitleg_bij_een_storing(authed):
    """Ronde 6 nr. 4: uitleg bij een storing, op de pagina en in de feed; blijft bij het opslaan van de instellingen;
    leeg = weg. De sleutel komt niet op de openbare pagina."""
    from app.models import Event

    statuspagina._cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    end = datetime.now(timezone.utc) - timedelta(hours=3)
    db.add(Event(kind="storing", level="ok", title="NAS is weer bereikbaar", service_id=nas, ts=end,
                 data={"down_s": 600, "down_at": (end - timedelta(seconds=600)).isoformat()}))
    await db.commit()
    await agen.aclose()
    cfg = (await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex}, {"id": nas}]})).json()
    inc = {x["name"]: x for x in cfg["storingen"]}
    key = inc["NAS"]["key"]
    assert inc["NAS"]["uitleg"] is None and key.startswith(f"{nas}|")
    assert (await authed.put("/api/statuspagina/uitleg", json={"key": "<script>", "tekst": "x"})).status_code == 422
    r = await authed.put("/api/statuspagina/uitleg", json={"key": key, "tekst": " Schijf vervangen, werkt weer. "})
    assert r.json() == {"key": key, "uitleg": "Schijf vervangen, werkt weer."}
    # Opslaan van de instellingen laat de uitleg staan.
    await authed.put("/api/statuspagina", json={"enabled": True, "title": "Thuis", "tiles": [{"id": plex}, {"id": nas}]})
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    pub = (await anon.get("/api/openbaar/status")).json()["storingen"]
    nasp = next(x for x in pub if x["name"] == "NAS")
    assert nasp["uitleg"] == "Schijf vervangen, werkt weer." and "key" not in nasp
    assert "Schijf vervangen, werkt weer." in (await anon.get("/api/openbaar/status.atom")).text
    await authed.put("/api/statuspagina/uitleg", json={"key": key, "tekst": ""})
    statuspagina._cache.clear()
    pub = (await anon.get("/api/openbaar/status")).json()["storingen"]
    assert next(x for x in pub if x["name"] == "NAS")["uitleg"] is None
    await anon.aclose()


async def test_gepland_onderhoud(authed):
    """Ronde 7 nr. 1: gepland onderhoud van de komende 7 dagen voor gekozen tegels, zonder de naam van het venster."""
    statuspagina._cache.clear()
    agen, db = await _db()
    plex, nas = await _fill(db)
    group = (await db.get(Service, plex)).group_id
    geheim = (await db.execute(select(Service).where(Service.name == "Geheim"))).scalar_one().id
    now = datetime.now(timezone.utc)
    db.add_all([
        MaintenanceWindow(name="kernel pve3", service_id=plex, repeat="once", start=now + timedelta(days=2), minutes=60),
        # Op de groep: telt voor Plex en NAS (op de pagina), niet voor Geheim.
        MaintenanceWindow(name="groep", group_id=group, repeat="once", start=now + timedelta(days=1), minutes=30),
        MaintenanceWindow(name="alleen geheim", service_id=geheim, repeat="once", start=now + timedelta(hours=3),
                          minutes=30),
        MaintenanceWindow(name="te laat", service_id=plex, repeat="once", start=now + timedelta(days=9), minutes=30),
        MaintenanceWindow(name="uit", service_id=plex, repeat="once", start=now + timedelta(hours=5), minutes=30,
                          enabled=False),
    ])
    await db.commit()
    await agen.aclose()
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films"}, {"id": nas}]})
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    r = await anon.get("/api/openbaar/status")
    got = r.json()["gepland"]
    assert [x["names"] for x in got] == [["Films", "NAS"], ["Films"]]
    first = datetime.fromisoformat(got[0]["van"])
    assert abs((first - (now + timedelta(days=1))).total_seconds()) < 2
    assert datetime.fromisoformat(got[0]["tot"]) - first == timedelta(minutes=30)
    for word in ("kernel", "pve3", "groep", "geheim", "Geheim"):
        assert word not in r.text
    await anon.aclose()


async def test_responstijd(authed):
    """Ronde 17 nr. 8: de gemiddelde responstijd van 24 uur, alleen als je dat aanzet."""
    statuspagina._cache.clear()
    agen, db = await _db()
    plex, _ = await _fill(db)
    await agen.aclose()
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films"}]})
    assert "ms_24h" not in (await anon.get("/api/openbaar/status")).json()["services"][0]
    r = await authed.put("/api/statuspagina", json={"enabled": True, "responstijd": True,
                                                     "tiles": [{"id": plex, "name": "Films"}]})
    assert r.json()["responstijd"] is True
    statuspagina._cache.clear()
    assert (await anon.get("/api/openbaar/status")).json()["services"][0]["ms_24h"] == 5
    await anon.aclose()


async def test_badges_ronde19(authed):
    """Ronde 19 nr. 1-3 (zoals Kuma): certificaatbadge, periode en een eigen label."""
    statuspagina._cache.clear()
    statuspagina._badge_cache.clear()
    agen, db = await _db()
    plex, _nas = await _fill(db)
    st = (await db.execute(select(ServiceState).where(ServiceState.service_id == plex))).scalar_one()
    st.cert_expires_at = datetime.now(timezone.utc) + timedelta(days=10, hours=1)
    await db.commit()
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    await authed.put("/api/statuspagina", json={"enabled": True, "tiles": [{"id": plex, "name": "Films"}]})
    r = await anon.get(f"/api/openbaar/badge/{plex}/certificaat.svg")
    assert r.status_code == 200 and ">10 dagen<" in r.text and "#d29922" in r.text and "Films certificaat" in r.text
    r = await anon.get(f"/api/openbaar/badge/{plex}/uptime.svg?dagen=30")
    assert r.status_code == 200 and "Films 30 d" in r.text and "50%" in r.text
    assert (await anon.get(f"/api/openbaar/badge/{plex}/uptime.svg?dagen=5")).status_code == 422
    r = await anon.get(f"/api/openbaar/badge/{plex}/ping.svg?uur=24")
    assert r.status_code == 200 and "Films ping 24 u" in r.text and ">5 ms<" in r.text
    assert (await anon.get(f"/api/openbaar/badge/{plex}/ping.svg?uur=2")).status_code == 422
    r = await anon.get(f"/api/openbaar/badge/{plex}.svg", params={"label": "  <i>Mijn   films</i> "})
    assert "&lt;i&gt;Mijn films&lt;/i&gt;" in r.text and "<i>" not in r.text
    r = await anon.get(f"/api/openbaar/badge/{plex}.svg", params={"label": "x" * 100})
    assert "x" * 40 in r.text and "x" * 41 not in r.text
    st.cert_expires_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db.commit()
    statuspagina._badge_cache.clear()
    r = await anon.get(f"/api/openbaar/badge/{plex}/certificaat.svg", params={"label": "TLS"})
    assert ">verlopen<" in r.text and "#e5534b" in r.text and ">TLS<" in r.text
    st.cert_expires_at = None
    await db.commit()
    statuspagina._badge_cache.clear()
    assert ">—<" in (await anon.get(f"/api/openbaar/badge/{plex}/certificaat.svg")).text
    await anon.aclose()
    await agen.aclose()
