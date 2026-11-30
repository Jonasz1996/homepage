"""Verbeterplan ronde 3, stap 2: achtergrondtaken (cronwrapper, tijdzone, toestand van verwijderde tegels)."""

import time
from datetime import datetime, timezone

from sqlalchemy import select

from app import tilestate
from app.config import apply_timezone, get_settings, tzinfo
from app.cron import probe, wrap
from app.models import AppState

from .test_capacity import _db
from .test_integrations import _group, _svc


def test_wrapper_v2_klein_resultaat_en_eigen_map():
    s = wrap.HP_CRON
    assert wrap.VERSION_MARK in s
    # Het resultaat past op één syslogregel: alleen de laatste 400 bytes (base64 ≈ 540 tekens).
    assert "tail -c 400" in s and "tail -c 3000" not in s
    # Geen vaste map onder /var/lib (een cronjob die niet als root draait, kan daar niet schrijven).
    assert "/var/lib/hp-cron" not in s and "mktemp -d" in s and 'rm -rf "$DIR"' in s


def test_scan_werkt_een_oude_wrapper_bij():
    sc = probe.script(set())
    assert wrap.VERSION_MARK in sc and "/usr/local/bin/hp-cron.new" in sc
    # Alleen als hij er al staat: de scan zet nergens een wrapper die er niet was.
    assert wrap.upgrade_script().startswith("if [ -f /usr/local/bin/hp-cron ]")


def test_tijdzone_uit_de_instelling(monkeypatch):
    old_tz = time.tzname
    import os
    before = os.environ.get("TZ")
    try:
        monkeypatch.setattr(get_settings(), "timezone", "Europe/Brussels")
        assert apply_timezone() == "Europe/Brussels"
        winter = datetime(2026, 1, 4, 2, 0, tzinfo=timezone.utc)
        assert winter.astimezone().strftime("%H:%M") == "03:00"
        assert str(tzinfo()) == "Europe/Brussels"
        monkeypatch.setattr(get_settings(), "timezone", "Mars/Olympus")
        assert apply_timezone() is None and str(tzinfo()) == "Europe/Brussels"
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()
    assert time.tzname == old_tz


async def test_toestand_van_een_verwijderde_tegel_gaat_mee(authed):
    g = await _group(authed)
    sid = await _svc(authed, g, "", "https://tunnel.jbogaert.be", name="Tunnel")
    other = await _svc(authed, g, "", "https://gw.jbogaert.be", name="GW")
    agen, db = await _db()
    db.add(AppState(key=f"net_tunnel:{sid}", value={"items": [{"name": "thuis", "status": "down"}],
                                                    "reported": ["thuis"]}))
    db.add(AppState(key=f"net_gw:{other}", value={}))
    db.add(AppState(key="net_tunnel:99999", value={}))
    await db.commit()
    await agen.aclose()
    assert (await authed.delete(f"/api/services/{sid}")).status_code == 200
    agen, db = await _db()
    keys = set((await db.execute(select(AppState.key).where(AppState.key.like("net_%")))).scalars())
    assert keys == {f"net_gw:{other}", "net_tunnel:99999"}
    assert await tilestate.purge(db) == 1
    await db.commit()
    keys = set((await db.execute(select(AppState.key).where(AppState.key.like("net_%")))).scalars())
    assert keys == {f"net_gw:{other}"}
    await agen.aclose()
