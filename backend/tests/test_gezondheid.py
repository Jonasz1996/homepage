import hashlib
import json
import os
import time
from datetime import date, datetime, timedelta, timezone

import pytest
from pathlib import Path

import asyncssh
import httpx
from sqlalchemy import select

from app.db import get_db
from app.health import domains as dom, probe, scan as hw, selfcheck as sc, snapshots as snap
from app.main import app
from app.models import AppState, Event, Notification, Reading, SshHost
from app.monitoring.checks import HttpClients

from .test_integrations import PVE, _group, _svc


def _smart_ata(serial, realloc=0, pending=0, temp=35, passed=True):
    return {"model_name": "WDC WD40EFRX", "serial_number": serial, "user_capacity": {"bytes": 4_000_000_000_000},
            "rotation_rate": 5400, "device": {"protocol": "ATA"}, "smart_status": {"passed": passed},
            "power_on_time": {"hours": 31000}, "temperature": {"current": temp},
            "ata_smart_attributes": {"table": [
                {"id": 5, "value": 100, "raw": {"value": realloc}},
                {"id": 197, "value": 100, "raw": {"value": pending}},
                {"id": 199, "value": 200, "raw": {"value": 0}},
                {"id": 194, "value": 115, "raw": {"value": 0x2300000023}}]}}


def _smart_nvme(used=12):
    return {"model_name": "Samsung SSD 980", "serial_number": "S64", "device": {"protocol": "NVMe"},
            "smart_status": {"passed": True}, "power_on_time": {"hours": 9000}, "temperature": {"current": 41},
            "nvme_smart_health_information_log": {"percentage_used": used, "media_errors": 0, "available_spare": 100,
                                                  "critical_warning": 0, "temperature": 41}}


def node_text(realloc=0, pending=0, cpu_milli=52000, used=12, scrub=None, health="ONLINE"):
    # De laatste scrub vijf dagen geleden (een vaste datum werd na 35 dagen "laatste scrub ... geleden").
    scrub = scrub or (datetime.now() - timedelta(days=5)).strftime("%a %b %d %H:%M:%S %Y")
    lsblk = {"blockdevices": [
        {"name": "sda", "model": "WDC WD40EFRX", "serial": "WD-1", "size": 4_000_000_000_000, "rota": True},
        {"name": "sdb", "model": "ST2000", "serial": "ZFL", "size": 2_000_000_000_000, "rota": True},
        {"name": "nvme0n1", "model": "Samsung SSD 980", "serial": "S64", "size": 1_000_000_000_000, "rota": False}]}
    standby = {"smartctl": {"messages": [{"string": "Device is in STANDBY mode, exit(2)", "severity": "error"}]},
               "device": {"protocol": "ATA"}}
    return "\n".join([
        "@@VIRT none", "@@MODEL |HP EliteDesk 800 G3", "@@LSBLK", json.dumps(lsblk),
        "@@SMART sda", json.dumps(_smart_ata("WD-1", realloc, pending)),
        "@@SMART sdb", json.dumps(standby),
        "@@SMART nvme0n1", json.dumps(_smart_nvme(used)),
        "@@ZLIST", f"rpool\t1000\t600\t400\t{health}\t12\t60",
        "@@ZSTATUS", "  pool: rpool", f" state: {health}",
        f"  scan: scrub repaired 0B in 00:10:12 with 0 errors on {scrub}", "errors: No known data errors",
        "@@TEMPS", "zone|acpitz|27800", "zone|x86_pkg_temp|51000",
        f"hwmon|coretemp|Package id 0|{cpu_milli}", "hwmon|coretemp|Core 0|50000", "hwmon|nvme|Composite|41850",
        "@@THROTTLE", ""])


PI_TEXT = "\n".join(["@@VIRT none", "@@MODEL Raspberry Pi 5 Model B Rev 1.0|", "@@LSBLK",
                     json.dumps({"blockdevices": []}), "@@NOSMART", "@@TEMPS", "zone|cpu-thermal|61250",
                     "@@THROTTLE", "50005"])


def test_parse_disks_pools_temps_and_throttle():
    m = probe.parse(node_text(realloc=8, scrub="Sun Sep 14 00:24:01 2026"))
    sda, sdb, nv = m["disks"]
    assert (sda["serial"], sda["realloc"], sda["ssd"], sda["temp"], sda["hours"]) == ("WD-1", 8, False, 35, 31000)
    assert probe.disk_level(sda) == ("warn", ["8 sectoren vervangen"])
    # Slapende schijf: niet gewekt, gegevens uit lsblk, geen fout.
    assert sdb["standby"] and sdb["serial"] == "ZFL" and probe.disk_level(sdb)[0] == "ok"
    assert nv["ssd"] and nv["wear_used"] == 12 and probe.disk_level(nv) == ("ok", [])
    assert probe.disk_level({**nv, "wear_used": 91})[0] == "warn"
    assert probe.disk_level(probe.smart("sdc", _smart_ata("X", pending=3)))[1] == ["3 sectoren wachten op herallocatie"]
    assert m["cpu_temp"] == 52.0 and m["model"] == "HP EliteDesk 800 G3"
    pool = m["pools"][0]
    assert (pool["name"], pool["cap"], pool["scrub_errors"]) == ("rpool", 60, 0)
    assert probe.pool_level(pool, datetime(2026, 9, 20)) == ("ok", [])
    assert probe.pool_level(pool, datetime(2026, 11, 1))[1] == ["laatste scrub 47 dagen geleden"]
    assert probe.pool_level({**pool, "health": "DEGRADED"}, datetime(2026, 9, 20))[0] == "err"

    pi = probe.parse(PI_TEXT)
    assert pi["model"] == "Raspberry Pi 5 Model B Rev 1.0" and not pi["smartctl"] and pi["cpu_temp"] == 61.25
    assert pi["throttle"]["now"] == ["te lage spanning", "vertraagd (throttling)"]
    assert pi["throttle"]["since_boot"] == ["te lage spanning", "vertraagd (throttling)"]


class FakeNode:
    def __init__(self, text):
        self.text = text
        self.key = asyncssh.generate_private_key("ssh-ed25519")

    async def handle(self, proc):
        if "@@VIRT" in (proc.command or ""):
            proc.stdout.write(self.text())
        proc.exit(0)

    async def start(self):
        class S(asyncssh.SSHServer):
            def begin_auth(self, u):
                return True

            def password_auth_supported(self):
                return True

            def validate_password(self, u, p):
                return p == "pw"

        self.server = await asyncssh.create_server(S, "127.0.0.1", 0, server_host_keys=[self.key],
                                                   process_factory=self.handle)
        return self.server.sockets[0].getsockname()[1]


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _host(authed, name, port, key):
    hid = (await authed.post("/api/ssh/hosts", json={"name": name, "host": "127.0.0.1", "port": port,
                                                     "password": "pw"})).json()["id"]
    agen, db = await _db()
    h = await db.get(SshHost, hid)
    h.host_key = key.export_public_key().decode()
    await db.commit()
    return hid


async def _titles(db):
    stmt = select(Notification).where(Notification.source != "auth").order_by(Notification.id)
    return [n.title for n in (await db.execute(stmt)).scalars()]


async def test_hardware_scan_alerts_and_api(authed):
    st = {"realloc": 0, "cpu": 52000}
    node = FakeNode(lambda: node_text(realloc=st["realloc"], cpu_milli=st["cpu"]))
    pi = FakeNode(lambda: PI_TEXT)
    hid = await _host(authed, "pve50", await node.start(), node.key)
    await _host(authed, "pi5", await pi.start(), pi.key)
    agen, db = await _db()
    v = await hw.run_health(db)
    await db.commit()
    assert [h["name"] for h in v["hosts"]] == ["pve50", "pi5"]
    assert v["hosts"][0]["level"] == "ok" and v["hosts"][1]["level"] == "warn"
    # Eerste ronde: alleen wat nu al mis is (throttling op de Pi).
    assert await _titles(db) == ["pi5: te lage spanning, vertraagd (throttling)"]

    st.update(realloc=8, cpu=91000)
    await hw.run_health(db)
    await db.commit()
    titles = await _titles(db)
    assert "pve50: schijf WDC WD40EFRX (sda) gaat achteruit" in titles
    assert "pve50: processor is 91 °C" in titles and len(titles) == 3
    # Nog eens: niets nieuws.
    await hw.run_health(db)
    await db.commit()
    assert len(await _titles(db)) == 3
    temps = (await db.execute(select(Reading).where(Reading.target == f"ssh:{hid}"))).scalars().all()
    assert {r.sensor for r in temps} == {"cpu", "disk:WD-1", "disk:S64"}

    data = (await authed.get("/api/health")).json()
    assert data["summary"]["hosts"] == 2 and data["summary"]["hot"] == ["pve50"]
    assert data["summary"]["warn"] >= 2 and data["hardware"]["hosts"][0]["disks"][1]["standby"]
    series = (await authed.get(f"/api/health/temps?hours=1&target=ssh:{hid}")).json()["series"]
    cpu = next(s for s in series if s["sensor"] == "cpu")
    assert cpu["points"][-1][1] == 91.0
    tl = (await authed.get("/api/timeline?kind=gezondheid")).json()["items"]
    assert any("processor" in i["title"] for i in tl)


def _pve_with_snapshots(now):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api2/json/cluster/resources":
            return httpx.Response(200, json=PVE)
        if p == "/api2/json/nodes/pve50/qemu/100/snapshot":
            return httpx.Response(200, json={"data": [
                {"name": "voor-update", "snaptime": int(now - 40 * 86400), "description": "opnsense 25.1\n"},
                {"name": "gisteren", "snaptime": int(now - 86400), "parent": "voor-update"},
                {"name": "current", "parent": "gisteren", "running": 1}]})
        if p == "/api2/json/nodes/pve50/lxc/101/snapshot":
            return httpx.Response(200, json={"data": [{"name": "current"}]})
        if req.method == "DELETE" and p == "/api2/json/nodes/pve50/qemu/100/snapshot/voor-update":
            return httpx.Response(200, json={"data": "UPID:pve50:del"})
        return httpx.Response(404)
    return handler


async def test_forgotten_snapshots_and_delete(authed, monkeypatch):
    g = await _group(authed)
    sid = await _svc(authed, g, "proxmox", "https://pve.example.com",
                     secrets={"username": "homepage@pve!dash", "password": "geheim"}, name="PVE")
    http = HttpClients(httpx.MockTransport(_pve_with_snapshots(time.time())))
    agen, db = await _db()
    v = await snap.run_snapshots(db, http, 14)
    await db.commit()
    assert [(s["name"], s["guest"], int(s["age_days"])) for s in v["items"]] == [
        ("voor-update", "opnsense", 40), ("gisteren", "opnsense", 1)]
    assert v["items"][0]["description"] == "opnsense 25.1"
    assert await _titles(db) == ["1 snapshot ouder dan 14 dagen"]
    await snap.run_snapshots(db, http, 14)
    await db.commit()
    assert len(await _titles(db)) == 1  # niet elke 6 uur opnieuw

    from app.routers import health as router
    monkeypatch.setattr(router, "clients", http)
    ref = {"service_id": sid, "node": "pve50", "type": "qemu", "vmid": 100, "name": "voor-update"}
    r = await authed.post("/api/health/snapshots/delete", json=ref)
    assert r.status_code == 200 and r.json()["task"] == "UPID:pve50:del"
    data = (await authed.get("/api/health")).json()
    assert [s["name"] for s in data["snapshots"]["items"]] == ["gisteren"]
    bad = await authed.post("/api/health/snapshots/delete", json={**ref, "name": "x;rm"})
    assert bad.status_code == 502
    audit = (await authed.get("/api/auth/audit?action=snapshot_delete")).json()["items"]
    assert audit[0]["detail"]["name"] == "voor-update"


RDAP_COM = {"objectClassName": "domain", "ldhName": "VOORBEELD.COM",
            "events": [{"eventAction": "registration", "eventDate": "2015-03-01T10:00:00Z"},
                       {"eventAction": "expiration", "eventDate": "EXP"}],
            "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["version", {}, "text", "4.0"],
                                                                           ["fn", {}, "text", "Cloudflare, Inc."]]]}],
            "status": ["client transfer prohibited"],
            "nameservers": [{"ldhName": "ADA.NS.CLOUDFLARE.COM"}, {"ldhName": "bob.ns.cloudflare.com"}]}


async def test_domains_rdap_manual_date_and_alerts(authed):
    soon = (date.today() + timedelta(days=20)).isoformat()
    # Ronde 34 nr. 2: ver weg maar relatief (een vaste datum, 2027-02-01, gaf na die dag een extra melding).
    far = (date.today() + timedelta(days=400)).isoformat()
    ns = {"list": RDAP_COM["nameservers"]}

    def handler(req: httpx.Request) -> httpx.Response:
        name = req.url.path.rsplit("/", 1)[-1]
        if name == "voorbeeld.com":
            return httpx.Response(200, json={**json.loads(json.dumps(RDAP_COM).replace("EXP", soon + "T00:00:00Z")),
                                             "nameservers": ns["list"]})
        if name == "example.com":
            return httpx.Response(200, json={"ldhName": "example.com", "events": [], "nameservers": []})
        return httpx.Response(404)

    http = HttpClients(httpx.MockTransport(handler))
    assert dom.clean("https://EXAMPLE.com/x") == "example.com" and dom.clean("geen domein") is None
    r = await authed.put("/api/health/settings", json={"cpu_warn": 85, "disk_warn": 55, "snapshot_days": 14,
                                                       "domains": [{"name": "voorbeeld.com"},
                                                                   {"name": "example.com", "expires": far},
                                                                   {"name": "bestaat-niet.org"}]})
    assert r.status_code == 200, r.text
    cfg = r.json()
    agen, db = await _db()
    v = await dom.run_domains(db, http, cfg["domains"])
    await db.commit()
    com, be, gone = v["items"]
    assert (com["expires"], com["source"], com["registrar"], com["days_left"]) == (soon, "rdap", "Cloudflare, Inc.", 20)
    assert com["nameservers"] == ["ada.ns.cloudflare.com", "bob.ns.cloudflare.com"]
    assert (be["expires"], be["source"]) == (far, "manueel")
    assert "kent dit domein niet" in gone["error"]
    assert await _titles(db) == ["Domein voorbeeld.com verloopt over 20 dagen"]
    ns["list"] = [{"ldhName": "ns1.kaper.example"}]
    await dom.run_domains(db, http, cfg["domains"])
    await db.commit()
    assert await _titles(db) == ["Domein voorbeeld.com verloopt over 20 dagen", "Nameservers van voorbeeld.com gewijzigd"]
    bad = await authed.put("/api/health/settings", json={**cfg, "domains": [{"name": "x", "expires": None}]})
    assert bad.status_code == 422


def test_key_encryption_round_trip():
    blob = sc.encrypt_key(b"geheime-sleutel", "een lange wachtzin", n=2 ** 12)
    assert sc.decrypt_key(blob, "een lange wachtzin") == b"geheime-sleutel"
    try:
        sc.decrypt_key(blob, "verkeerd")
    except Exception:
        pass
    else:
        raise AssertionError("verkeerde wachtzin mag niet lukken")


@pytest.mark.echte_klok
async def test_selfcheck_backup_offsite_and_worker(authed, tmp_path, monkeypatch):
    from app.config import get_settings
    src, dst = tmp_path / "backups", tmp_path / "offsite"
    src.mkdir()
    s = get_settings()
    monkeypatch.setattr(s, "backup_dir", src)
    monkeypatch.setattr(s, "offsite_dir", dst)
    # Een vaste, lege schijf: vanaf 75% komt er een melding bij, en zo vol mag de schijf van de testmachine zijn.
    monkeypatch.setattr(sc, "disk", lambda p: {"path": str(p), "total": 100, "used": 10, "free": 90, "pct": 10.0})
    agen, db = await _db()

    # Geen dump, geen worker: allebei gemeld.
    v = await sc.run_selfcheck(db, offsite_on=True)
    await db.commit()
    assert v["stale"] and "bestaat niet" in v["offsite"]["error"]
    assert await _titles(db) == ["Geen recente back-up van de homepage", "Kopie van de back-up buiten de container mislukt"]

    (src / "homepage-2026-10-03.dump").write_bytes(b"PGDMP-oud")
    old = time.time() - 3 * 86400
    os.utime(src / "homepage-2026-10-03.dump", (old, old))
    (src / "homepage-2026-10-04.dump").write_bytes(b"PGDMP" + b"x" * 100)
    dst.mkdir()
    r = await authed.put("/api/health/offsite-key", json={"passphrase": "kort"})
    assert r.status_code == 422
    r = await authed.put("/api/health/offsite-key", json={"passphrase": "een lange wachtzin"})
    assert r.status_code == 200 and r.json()["set"]
    v = await sc.run_selfcheck(db, offsite_on=True)
    await db.commit()
    assert not v["stale"] and v["backups"][0]["name"] == "homepage-2026-10-04.dump"
    assert v["offsite"]["error"] is None and v["offsite"]["count"] == 2 and v["offsite"]["key"]
    blob = json.loads((dst / "secret.key.enc").read_text())
    assert sc.decrypt_key(blob, "een lange wachtzin") == s.secret_key_file.read_bytes()
    leesmij = (dst / "LEESMIJ.txt").read_text()
    assert "pg_restore" in leesmij and "Bij de laatste kopie: " in leesmij
    if db.bind.dialect.name == "postgresql":  # met de versie die nodig is om terug te zetten
        assert "Bij de laatste kopie: PostgreSQL " in leesmij
    # Een kapotte dump valt op als pg_restore er is (anders: onbekend, geen melding).
    assert v["verified"]["name"] == "homepage-2026-10-04.dump"
    assert v["verified"]["ok"] in (False, None)
    assert v["db"]["total"] is None or v["db"]["total"] > 0

    # Worker: nog nooit gemeld → niet "dood" melden; daarna stil → één melding, en weer terug.
    data = (await authed.get("/api/health/summary")).json()
    assert "worker draait niet" in data["problems"]
    await sc.heartbeat(db, datetime.now(timezone.utc))
    await db.commit()
    assert "worker draait niet" not in (await authed.get("/api/health/summary")).json()["problems"]
    hb = await db.get(AppState, sc.HEARTBEAT_KEY)
    hb.value = {**hb.value, "at": (datetime.now(timezone.utc) - timedelta(minutes=9)).isoformat()}
    await db.commit()
    await authed.get("/api/health/summary")
    await authed.get("/api/health/summary")
    agen2, db2 = await _db()
    titles = await _titles(db2)
    assert titles.count("De worker van de homepage draait niet") == 1


async def test_selfcheck_uurtotalen(authed, tmp_path, monkeypatch):
    """Gezondheid › homepage zegt tot waar de worker de checks per uur optelde, en telt het als waarschuwing als
    dat meer dan een dag achterloopt."""
    from app.config import get_settings
    from app.monitoring import rollup
    monkeypatch.setattr(get_settings(), "backup_dir", tmp_path)
    monkeypatch.setattr(sc, "disk", lambda p: {"path": str(p), "total": 100, "used": 10, "free": 90, "pct": 10.0})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    db.add(AppState(key=rollup.KEY, value={"until": (rollup.floor_hour(now) - timedelta(days=2)).isoformat()}))
    await db.commit()
    warn = lambda: authed.get("/api/health/summary")
    before = (await warn()).json()["warn"]
    v = await sc.run_selfcheck(db, offsite_on=False)
    await db.commit()
    assert v["rollup"]["late"] and v["rollup"]["behind_h"] >= 48
    assert (await warn()).json()["warn"] == before + 1
    assert (await authed.get("/api/health")).json()["selfcheck"]["rollup"]["late"] is True

    st = await db.get(AppState, rollup.KEY)
    st.value = {"until": rollup.floor_hour(now).isoformat()}
    await db.commit()
    v = await sc.run_selfcheck(db, offsite_on=False)
    await db.commit()
    assert v["rollup"] == {"until": rollup.floor_hour(now).isoformat(), "behind_h": 0, "late": False}
    assert (await warn()).json()["warn"] == before
    await agen.aclose()



async def test_uurtotalen_ingehaald_voor_de_volgende_zelfcontrole(authed, tmp_path, monkeypatch):
    """De zelfcontrole loopt maar elk uur. Haalt de worker de uurtotalen intussen in, dan telt Gezondheid ze meteen
    niet meer als achter (de stand komt van nu, niet van de laatste zelfcontrole)."""
    from app.config import get_settings
    from app.monitoring import rollup
    monkeypatch.setattr(get_settings(), "backup_dir", tmp_path)
    monkeypatch.setattr(sc, "disk", lambda p: {"path": str(p), "total": 100, "used": 10, "free": 90, "pct": 10.0})
    agen, db = await _db()
    now = datetime.now(timezone.utc)
    db.add(AppState(key=rollup.KEY, value={"until": (rollup.floor_hour(now) - timedelta(days=2)).isoformat()}))
    await db.commit()
    v = await sc.run_selfcheck(db, offsite_on=False)
    await db.commit()
    assert v["rollup"]["late"]
    late = (await authed.get("/api/health/summary")).json()["warn"]

    st = await db.get(AppState, rollup.KEY)
    st.value = {"until": rollup.floor_hour(now).isoformat()}
    await db.commit()
    assert (await authed.get("/api/health/summary")).json()["warn"] == late - 1
    assert (await authed.get("/api/health")).json()["selfcheck"]["rollup"]["late"] is False
    # De opgeslagen zelfcontrole zelf blijft ongemoeid tot de volgende ronde.
    stored = (await db.execute(select(AppState.value).where(AppState.key == sc.STATE_KEY))).scalar()
    assert stored["rollup"]["late"] is True
    await agen.aclose()

def test_leesmij_met_versies():
    t = sc.readme({"postgresql": "15.14", "timescaledb": "2.28.1"})
    assert "Bij de laatste kopie: PostgreSQL 15.14 met TimescaleDB 2.28.1." in t
    assert "CREATE EXTENSION timescaledb VERSION '2.28.1'" in t and "PostgreSQL 15." in t
    assert "apt install timescaledb-2-2.28.1-postgresql-15" in t and "timescaledb_post_restore" in t
    t = sc.readme({"postgresql": "17.6", "timescaledb": None})
    assert "PostgreSQL 17.6, zonder TimescaleDB" in t and "VERSION" not in t and "timescaledb_" not in t
    # De rest (runuser, de migraties, dezelfde opdrachten als homepage-terugzetten): test_leesmij.


async def test_selfcheck_test_van_de_back_up(authed, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "backup_dir", tmp_path)
    monkeypatch.setattr(sc, "disk", lambda p: {"path": str(p), "total": 100, "used": 10, "free": 90, "pct": 10.0})
    agen, db = await _db()
    now = datetime.now(timezone.utc).replace(microsecond=0)

    async def run():
        v = await sc.run_selfcheck(db, offsite_on=False)
        await db.commit()
        return v["restore"]

    # Nog nooit getest (de timer loopt pas op de 1e van de maand): onthouden sinds wanneer.
    r = await run()
    assert r["status"] is None and r["missing_since"]
    assert (await run())["missing_since"] == r["missing_since"]

    def result(days_ago: int, ok: str, why: str = "", log: str = "1") -> str:
        at = (now - timedelta(days=days_ago)).isoformat()
        (tmp_path / sc.RESTORE_FILE).write_text(
            f"at={at}\ndump=homepage-2026-10-01.dump\nok={ok}\nwhy={why}\nseconden=37\nalembic=0023\n"
            "tabellen=alembic_version:1,check_results:52000,log_entries:0,services:42,users:1\n"
            f"timescaledb=2.17.2\npostgresql=16.15\nlog={log}\n")
        return at

    good = result(30, "1")
    r = await run()
    assert r == {"at": good, "dump": "homepage-2026-10-01.dump", "status": "ok", "why": None, "seconds": 37,
                 "alembic": "0023", "timescaledb": "2.17.2", "postgresql": "16.15", "last_ok": good, "log": True,
                 "tables": {"alembic_version": 1, "check_results": 52000, "log_entries": 0, "services": 42, "users": 1}}
    assert "terugzetten mislukt" not in (await authed.get("/api/health/summary")).json()["problems"]

    # Mislukt: één melding per test, ook als de zelfcontrole nog eens loopt.
    bad = result(1, "0", 'pg_restore: COPY failed for table "users": ERROR:  kapot')
    r = await run()
    await run()
    assert r["status"] == "fout" and r["at"] == bad and r["last_ok"] == good and "COPY failed" in r["why"]
    titles = await _titles(db)
    assert titles.count("Back-up van de homepage lukt niet terug te zetten") == 1
    note = (await db.execute(select(Notification).where(
        Notification.title == "Back-up van de homepage lukt niet terug te zetten"))).scalar_one()
    assert note.level == "err" and "COPY failed" in note.body and "systemctl start homepage-backuptest" in note.body
    assert f"Wat pg_restore schreef: {tmp_path / 'backuptest.log'}." in note.body
    assert "terugzetten mislukt" in (await authed.get("/api/health/summary")).json()["problems"]
    items = {i["key"]: i for i in (await authed.get("/api/attention")).json()["items"]}
    assert items["selfrestore"]["level"] == "err" and "backuptest.log" in items["selfrestore"]["text"]
    # Mislukt vóór pg_restore (PostgreSQL niet bereikbaar): geen verwijzing naar een log van een vorige keer.
    early = result(0, "0", "PostgreSQL niet bereikbaar: connection refused", log="")
    assert (await run())["log"] is False
    note = (await db.execute(select(Notification).where(
        Notification.title == "Back-up van de homepage lukt niet terug te zetten").order_by(Notification.id.desc())
    )).scalars().first()
    assert "niet bereikbaar" in note.body and "backuptest.log" not in note.body
    items = {i["key"]: i for i in (await authed.get("/api/attention")).json()["items"]}
    assert items["selfrestore"]["since"] == early and "backuptest.log" not in items["selfrestore"]["text"]
    # De volgende maand weer gelukt: op de tijdlijn, en geen punt meer.
    result(0, "1")
    assert (await run())["status"] == "ok"
    events = [e.title for e in (await db.execute(select(Event))).scalars()]
    assert "Terugzetten van de back-up van de homepage lukt weer" in events
    assert "selfrestore" not in {i["key"] for i in (await authed.get("/api/attention")).json()["items"]}
    # Een onleesbaar resultaat telt als nooit getest; wat er laatst lukte, blijft onthouden.
    (tmp_path / sc.RESTORE_FILE).write_text("rommel\n")
    r = await run()
    assert r["status"] is None and r["last_ok"]


async def test_sleutel_buiten_de_container_verouderd(authed, tmp_path, monkeypatch):
    from app.config import get_settings
    s = get_settings()
    src, dst, key = tmp_path / "backups", tmp_path / "offsite", tmp_path / "secret.key"
    src.mkdir()
    dst.mkdir()
    key.write_bytes(b"sleutel-1")
    monkeypatch.setattr(s, "backup_dir", src)
    monkeypatch.setattr(s, "offsite_dir", dst)
    monkeypatch.setattr(s, "secret_key_file", key)
    monkeypatch.setattr(sc, "disk", lambda p: {"path": str(p), "total": 100, "used": 10, "free": 90, "pct": 10.0})
    (src / f"homepage-{date.today()}.dump").write_bytes(b"PGDMP" + b"x" * 100)
    agen, db = await _db()

    async def run():
        v = await sc.run_selfcheck(db, offsite_on=True)
        await db.commit()
        return v["offsite"]

    async def key_state():
        return (await db.get(AppState, sc.KEY_STATE, populate_existing=True)).value

    # De wachtzin zet de sha256 van secret.key naast de versleutelde sleutel.
    assert (await authed.put("/api/health/offsite-key", json={"passphrase": "een lange wachtzin"})).status_code == 200
    assert (await key_state())["sha256"] == hashlib.sha256(b"sleutel-1").hexdigest()
    assert (await run())["key_stale"] is False

    # secret.key verandert: de kopie daar is oud. Eén melding, een rood punt, en de veiligheidscheck zegt het ook.
    key.write_bytes(b"sleutel-2")
    assert (await run())["key_stale"] is True
    await run()
    assert (await _titles(db)).count("Sleutel in de kopie buiten de container is verouderd") == 1
    assert "sleutel buiten de container verouderd" in (await authed.get("/api/health/summary")).json()["problems"]
    items = {i["key"]: i for i in (await authed.get("/api/attention")).json()["items"]}
    assert items["offsite-sleutel"]["level"] == "err" and "wachtzin opnieuw" in items["offsite-sleutel"]["text"]
    checks = {c["key"]: c for c in (await authed.get("/api/security/check")).json()["checks"]}
    assert checks["secret"]["level"] == "warn"

    # Opnieuw ingesteld: weer in orde.
    assert (await authed.put("/api/health/offsite-key", json={"passphrase": "een lange wachtzin"})).status_code == 200
    assert (await run())["key_stale"] is False
    assert "offsite-sleutel" not in {i["key"] for i in (await authed.get("/api/attention")).json()["items"]}

    # Ingesteld met een vorige versie (zonder sha256): de sleutel van nu wordt aangenomen, een latere wijziging valt op.
    st = await db.get(AppState, sc.KEY_STATE, populate_existing=True)
    st.value = {k: x for k, x in st.value.items() if k != "sha256"}
    await db.commit()
    assert (await run())["key_stale"] is False
    assert (await key_state())["sha256"] == hashlib.sha256(b"sleutel-2").hexdigest()
    key.write_bytes(b"sleutel-3")
    assert (await run())["key_stale"] is True


async def test_settings_and_scan_endpoints(authed):
    r = await authed.get("/api/health")
    assert r.status_code == 200
    d = r.json()
    assert d["settings"]["snapshot_days"] == 14 and not d["offsite_key"]["set"]
    assert (await authed.post("/api/health/scan/onbekend")).status_code == 404
    assert (await authed.put("/api/health/settings", json={"cpu_warn": 20, "disk_warn": 55, "snapshot_days": 14})
            ).status_code == 422
    assert Path(d["offsite_dir"]).name == "homepage-backup"


def test_parse_overleeft_rare_uitvoer():
    """Webcheck 13/12: een blok met een andere vorm gaf een AttributeError voor de hele machine."""
    from app.health import probe as pr
    text = "@@VIRT none\n@@LSBLK\n[1, 2]\n@@SMART sda\n{\"smartctl\": {\"messages\": [\"tekst\"]}, \"power_mode\": 3}\n"
    out = pr.parse(text)
    assert out["virt"] == "none" and len(out["disks"]) == 1 and out["disks"][0]["dev"] == "sda"


async def test_pve_node_zonder_hostsleutel_staat_erbij(authed):
    """Webcheck 13/12: Gezondheid toonde alleen I9; nodes zonder bevestigde hostsleutel vielen stil weg."""
    from app.models import SshHost
    agen, db = await _db()
    db.add(SshHost(name="pve51", host="192.0.2.51", port=22, source="pve:1:node/pve51"))
    await db.commit()
    hosts = await hw.collect(db)
    row = next(h for h in hosts if h["name"] == "pve51")
    assert row["todo"].startswith("hostsleutel nog niet bevestigd") and not row["error"]
    hw.evaluate(row, __import__("datetime").datetime.now(__import__("datetime").timezone.utc))
    assert row["level"] == "unknown"
