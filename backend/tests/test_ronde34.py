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


def _bxl(*a):
    from zoneinfo import ZoneInfo

    return datetime(*a, tzinfo=ZoneInfo("Europe/Brussels"))


def test_cron_bij_zomertijd():
    """Ronde 34 nr. 5: 02:30 bestaat niet op 28 maart 2027: cron draait om 03:00 (01:00 UTC), niet om 03:30."""
    from zoneinfo import ZoneInfo

    from app.cron.schedule import occurrences, parse_cron

    tz = ZoneInfo("Europe/Brussels")
    utc = timezone.utc
    spec = parse_cron("30 2 * * *")
    got = occurrences(spec, _bxl(2027, 3, 27, 0, 0), _bxl(2027, 3, 30, 0, 0), tz)
    assert got == [datetime(2027, 3, 27, 1, 30, tzinfo=utc), datetime(2027, 3, 28, 1, 0, tzinfo=utc),
                   datetime(2027, 3, 29, 0, 30, tzinfo=utc)]
    # Terug naar wintertijd (31 oktober 2027): 02:30 komt twee keer voor, cron draait één keer, de eerste keer.
    got = occurrences(spec, _bxl(2027, 10, 31, 0, 0), _bxl(2027, 11, 1, 0, 0), tz)
    assert got == [datetime(2027, 10, 31, 0, 30, tzinfo=utc)]
    # Een gewoon uur verandert niet.
    assert occurrences(parse_cron("0 4 * * *"), _bxl(2027, 3, 28, 0, 0), _bxl(2027, 3, 29, 0, 0), tz) == [
        datetime(2027, 3, 28, 2, 0, tzinfo=utc)]


async def test_kapotte_bron_maakt_aandacht_niet_leeg(client, monkeypatch, caplog):
    """Ronde 34 nr. 6: een bron die een fout gooit, wordt één punt; de andere bronnen tellen nog mee."""
    async def kapot(db, now, ctx):
        raise KeyError("geheim-token-123")

    async def goed(db, now, ctx):
        return [attention.item("goed", "info", "homepage", "Goed punt")]
    monkeypatch.setattr(attention, "SOURCES", [kapot, goed])
    agen, db = await _db()
    try:
        data = await attention.collect(db)
    finally:
        await agen.aclose()
    by = {i["key"]: i for i in data["items"]}
    assert "goed" in by and by["bron-fout:kapot"]["area"] == "homepage"
    assert "KeyError" in by["bron-fout:kapot"]["text"] and "geheim-token-123" not in str(data)


async def test_diagnose_met_een_kapot_deel(authed, monkeypatch):
    """Ronde 34 nr. 7: faalt één deel van de diagnose, dan staat daar {"fout": soort} en komt de rest er wel."""
    from app import diagnose

    async def kapot(*a):
        raise ValueError("geheim-in-de-fout")
    monkeypatch.setattr(diagnose, "_noodplan", kapot)
    monkeypatch.setattr(diagnose, "_nodes", kapot)
    r = await authed.get("/api/diagnose")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["noodplan"] == {"fout": "ValueError"} and data["nodes"] == {"fout": "ValueError"}
    assert "aandacht" in data and "audit" in data and "geheim-in-de-fout" not in r.text


async def test_bronfout_lekt_niets_via_de_api(authed, monkeypatch):
    """Ronde 34 nr. 8: de tekst van een fout (daar kan een token of wachtwoord in staan) komt nooit in /api/attention
    of de diagnose; alleen de soort. Zonder login geen Aandacht."""
    async def kapot(db, now, ctx):
        raise RuntimeError("Bearer sk-geheim-999 voor https://root:pw@host")
    monkeypatch.setattr(attention, "SOURCES", [*attention.SOURCES, kapot])
    for url in ("/api/attention", "/api/diagnose"):
        r = await authed.get(url)
        assert r.status_code == 200, url
        assert "RuntimeError" in r.text and "sk-geheim-999" not in r.text and "root:pw" not in r.text, url
    await authed.post("/api/auth/logout")
    assert (await authed.get("/api/attention")).status_code == 401
