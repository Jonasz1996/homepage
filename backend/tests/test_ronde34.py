"""Ronde 34: tijdbestendig."""
import re
from datetime import datetime, timezone
from pathlib import Path

from app import attention, nodesleutel
from app.models import AppState

from .test_buitenaf import _db


def test_elk_gebied_van_aandacht_bestaat():
    """Ronde 34 nr. 1: elke item(...) in attention.py gebruikt een gebied uit AREAS (anders crashte Aandacht)."""
    src = Path(attention.__file__).read_text()
    found = re.findall(r'item\(\s*(?:f?"[^"]*"|[a-z_]+)\s*,\s*(?:"(?:err|warn|info)"|[a-z_]+)\s*,\s*"([^"]+)"', src)
    assert len(found) > 50
    assert sorted({a for a in found if a not in attention.AREAS}) == []


async def _zet(db, key, value):
    st = await db.get(AppState, key)
    if st:
        st.value = value
    else:
        db.add(AppState(key=key, value=value))


async def test_aandacht_met_alle_nodeproblemen(authed):
    """Ronde 34 nr. 1: twee versies, een verkeerde klok en een volle schijf tegelijk: Aandacht en de diagnose werken."""
    now = datetime.now(timezone.utc)
    at = now.isoformat()
    agen, db = await _db()
    try:
        await _zet(db, nodesleutel.KEY, {
            "hp1": {"at": at, "code": "aaa", "stale": True, "skew": 120.0, "key": "k1"},
            "hp2": {"at": at, "code": "bbb", "skew": 0.1, "key": "k1"}})
        await _zet(db, nodesleutel.RES_KEY, {"hp1": {"at": at, "disk_free_gb": 0.5, "disk_free_pct": 1.0, "load": 0.1}})
        await db.commit()
        data = await attention.collect(db)
    finally:
        await agen.aclose()
    keys = {i["key"]: i["area"] for i in data["items"]}
    assert keys["node-versies"] == keys["node-klok"] == keys["node-schijf"] == "homepage"
    r = await authed.get("/api/attention")
    assert r.status_code == 200, r.text
    assert (await authed.get("/api/diagnose")).status_code == 200


async def test_onbekend_gebied_crasht_niet(client, monkeypatch):
    """Ronde 34 nr. 1: een bron met een onbekend gebied komt onder homepage, zonder fout."""
    async def rare(db, now, ctx):
        return [attention.item("raar", "warn", "bestaat-niet", "Raar punt")]
    monkeypatch.setattr(attention, "SOURCES", [*attention.SOURCES, rare])
    agen, db = await _db()
    try:
        data = await attention.collect(db)
    finally:
        await agen.aclose()
    assert next(i for i in data["items"] if i["key"] == "raar")["area"] == "homepage"


def test_tijdreis_alleen_op_vraag(monkeypatch):
    """Ronde 34 nr. 3: zonder TIJDREIS_DAGEN geen tijdreis (en geen time-machine nodig); met een getal wel."""
    from . import tijdreis

    monkeypatch.delenv("TIJDREIS_DAGEN", raising=False)
    assert tijdreis.dagen() == 0
    monkeypatch.setenv("TIJDREIS_DAGEN", "onzin")
    assert tijdreis.dagen() == 0
    monkeypatch.setenv("TIJDREIS_DAGEN", "400")
    assert tijdreis.dagen() == 400
