"""Controle 20/12: tests voor wat 0.10.0-0.11.0 toevoegde zonder tests (die werden in de publieke repository gemaakt,
waar de testsuite niet staat): crashlog, Docker-back-up, hartslag van de worker, onbekende bron als buiten,
meldingen van buitenaf in web push."""

import logging
import types
from datetime import datetime, timedelta, timezone

from app import crashlog, i18n, logring, outside, proxy
from app.config import get_settings
from app.health import beat, dockerbackup
from app.models import AppState
from app.monitoring import webpush

from .test_alleen_lezen import _kijker
from .test_buitenaf import _Conn, _db


# --- crashlog -------------------------------------------------------------------------------------------------------

def _crash(msg: str) -> None:
    log = logging.getLogger("homepage.test")
    try:
        raise RuntimeError(msg)
    except RuntimeError:
        log.exception("Fout bij %s", "de test")


async def test_crashlog_bewaart_gemaskeerd_en_alleen_voor_de_beheerder(authed, monkeypatch):
    logring.install("api")
    monkeypatch.setattr(logring, "_crash_saved", logring._ring.crash_total)
    _crash("token=supergeheim1234567890 bij https://user:wachtwoord@example.com/x")
    d = (await authed.get("/api/crashlog")).json()
    assert d["instellingen"] == {"aan": True, "bewaren": crashlog.DEFAULT_KEEP}
    e = d["entries"][0]
    assert e["rol"] == "api" and e["type"] == "RuntimeError" and e["msg"] == "Fout bij de test"
    assert "supergeheim1234567890" not in e["trace"] and "wachtwoord@" not in e["trace"]
    # Al bewaard: een tweede keer openen voegt niets toe.
    assert len((await authed.get("/api/crashlog")).json()["entries"]) == 1
    c, _ = await _kijker(authed)
    try:
        assert (await c.get("/api/crashlog")).status_code == 403
        assert (await c.get("/api/crashlog/export")).status_code == 403
    finally:
        await c.aclose()
    r = await authed.get("/api/crashlog/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.json()["export"] == "homepage-crashlog" and len(r.json()["entries"]) == 1


async def test_crashlog_uit_en_bewaren(authed, monkeypatch):
    logring.install("api")
    monkeypatch.setattr(logring, "_crash_saved", logring._ring.crash_total)
    r = await authed.put("/api/crashlog/instellingen", json={"aan": False, "bewaren": 20})
    assert r.status_code == 200 and r.json()["instellingen"] == {"aan": False, "bewaren": 20}
    _crash("uit")
    assert (await authed.get("/api/crashlog")).json()["entries"] == []
    assert (await authed.put("/api/crashlog/instellingen", json={"aan": True, "bewaren": 5})).status_code == 422
    await authed.put("/api/crashlog/instellingen", json={"aan": True, "bewaren": 20})
    for i in range(25):
        _crash(f"nr {i}")
    assert len((await authed.get("/api/crashlog")).json()["entries"]) == 20
    r = await authed.delete("/api/crashlog")
    assert r.status_code == 200 and r.json()["entries"] == []


async def test_crashlog_niet_buiten_te_exporteren(authed):
    r = await authed.get("/api/crashlog/export", headers={"CF-Connecting-IP": "203.0.113.9",
                                                          "X-Homepage-Via-CF": "1"})
    assert r.status_code in (403, 404), r.text


# --- Docker-back-up en hartslag -------------------------------------------------------------------------------------

def test_pg_env_uit_de_database_url():
    env = dockerbackup.pg_env("postgresql+asyncpg://homepage:p%40ss%2Fw0rd@db:5433/homepage")
    assert env == {"PGDATABASE": "homepage", "PGHOST": "db", "PGPORT": "5433", "PGUSER": "homepage",
                   "PGPASSWORD": "p@ss/w0rd"}
    assert dockerbackup.pg_env("postgresql+asyncpg:///homepage") == {"PGDATABASE": "homepage"}


def test_wanneer_een_nieuwe_dump(tmp_path):
    tz = timezone(timedelta(hours=1))
    nacht = datetime(2026, 12, 20, 2, 0, tzinfo=tz)
    assert dockerbackup.due(tmp_path, nacht)  # nog geen enkele dump
    gisteren = tmp_path / "homepage-2026-12-19.dump"
    gisteren.write_bytes(b"x")
    t = (nacht - timedelta(hours=3)).timestamp()
    import os
    os.utime(gisteren, (t, t))
    assert not dockerbackup.due(tmp_path, nacht)  # vóór 03:30 en de laatste is jonger dan 26 uur
    assert dockerbackup.due(tmp_path, nacht.replace(hour=4))
    (tmp_path / "homepage-2026-12-20.dump").write_bytes(b"x")
    assert not dockerbackup.due(tmp_path, nacht.replace(hour=4))  # die van vandaag is er al


async def test_docker_back_up_alleen_in_docker(monkeypatch):
    monkeypatch.setattr(get_settings(), "beheerd_door", "")
    assert await dockerbackup.run_docker_backup() is None


def test_hartslag_van_de_worker(monkeypatch):
    from app.health.selfcheck import HEARTBEAT_KEY

    ages = []

    async def fake_age():
        return ages[0]

    monkeypatch.setattr(beat, "_age", fake_age)
    ages[:] = [None]
    assert beat.main() == 1
    ages[:] = [beat.MAX_AGE + 1]
    assert beat.main() == 1
    ages[:] = [5.0]
    assert beat.main() == 0
    assert HEARTBEAT_KEY  # dezelfde sleutel als de worker schrijft


# --- onbekende bron telt als buiten ---------------------------------------------------------------------------------

async def test_docker_gateway_en_proxy_zonder_xff_tellen_als_buiten(authed, monkeypatch):
    agen, db = await _db()
    try:
        monkeypatch.setattr(outside, "docker_gateway", lambda: "172.18.0.1")
        w = await outside.where(_Conn("172.18.0.1"), db)
        assert w["outside"] is True and w["why"] == outside.GATEWAY_WHY
        monkeypatch.setattr(proxy, "is_trusted", lambda ip: str(ip) == "192.168.1.245")
        w = await outside.where(_Conn("192.168.1.245"), db)
        assert w["outside"] is True and w["why"] == outside.NO_XFF_WHY
        assert (await outside.where(_Conn("192.168.1.20"), db))["outside"] is False
        assert (await outside.where(_Conn("127.0.0.1"), db))["outside"] is False
    finally:
        await agen.aclose()


def test_docker_gateway_alleen_in_docker(monkeypatch):
    monkeypatch.setattr(get_settings(), "beheerd_door", "")
    monkeypatch.setattr(outside, "_gw", (float("-inf"), "172.18.0.1"))
    assert outside.docker_gateway() is None


async def test_eigen_publiek_ip_standaard_uit(authed):
    agen, db = await _db()
    try:
        db.add(AppState(key="public_ip", value={"ip": "81.82.83.85"}))
        await db.commit()
        assert (await outside.settings(db))["home_ip"] is False
        assert (await outside.where(_Conn("81.82.83.85"), db))["outside"] is True
    finally:
        await agen.aclose()


# --- web push: tekst van buitenaf niet vertalen ---------------------------------------------------------------------

def test_web_push_vertaalt_tekst_van_buitenaf_niet(monkeypatch):
    monkeypatch.setattr(i18n, "huidige", lambda: "en")
    monkeypatch.setattr(i18n, "standaard_cached", lambda: "en")
    n = types.SimpleNamespace(id=1, push_key=None, title="Plex: storing", body="Onbekend adres", level="err",
                              source="syslog")
    p = webpush.payload_for(n)
    assert p["title"] == "Plex: storing" and p["body"] == "Onbekend adres"
    n.source = "monitor"
    p = webpush.payload_for(n)
    assert p["title"] == "Plex: outage" and p["body"] == "Unknown address"
