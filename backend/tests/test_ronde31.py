"""Ronde 31: meer nodes in één oogopslag (versie, sleutel, client secret), het auditlog op datum, en kleinigheden."""

from datetime import datetime, timedelta, timezone

from app import attention, codeversie, nodesleutel
from app.models import AppState

from .test_buitenaf import _db


def _n(code, at, stale=False, key="aaa"):
    return {"key": key, "oidc": "geen", "at": at.isoformat(), "code": code, "stale": stale}


def test_versie_problemen():
    now = datetime.now(timezone.utc)
    same = {"hp1": _n("c1", now), "hp2": _n("c1", now), "hp3": _n("c1", now)}
    assert nodesleutel.versie_problemen(same, now) == []
    # Eén node niet herstart na de update.
    probs = nodesleutel.versie_problemen({**same, "hp3": _n("c0", now, stale=True)}, now)
    assert len(probs) == 2 and "hp3" in probs[0] and "restart" in probs[0] and "hp3" in probs[1]
    # Een node die al uren niets meldde (uit, weg uit het cluster), telt niet mee voor de versie.
    assert nodesleutel.versie_problemen({**same, "hp4": _n("c0", now - timedelta(hours=3))}, now) == []
    # Een oudere record zonder code (vóór ronde 31) ook niet.
    assert nodesleutel.versie_problemen({**same, "hp5": {"key": "aaa", "at": now.isoformat()}}, now) == []


def test_inhoud_hangt_niet_af_van_tijdstippen():
    assert codeversie.content() == codeversie.CONTENT and len(codeversie.CONTENT) == 12


async def test_node_versie_in_aandacht(authed):
    agen, db = await _db()
    try:
        now = datetime.now(timezone.utc)
        nodes = await nodesleutel.report(db, now)
        me = nodes[nodesleutel.node_name()]
        assert me["code"] == codeversie.CONTENT and me["stale"] is False and me["started"]
        assert await attention.node_versies(db, now, {}) == []
        st = await db.get(AppState, nodesleutel.KEY)
        st.value = {**st.value, "hp-oud": _n("oud", now, key=me["key"])}
        await db.flush()
        items = await attention.node_versies(db, now, {})
        assert len(items) == 1 and items[0]["level"] == "warn" and "hp-oud" in items[0]["text"]
        assert items[0]["fix"] == {"window": "health", "tab": "homepage"}
    finally:
        await agen.aclose()


async def test_gezondheid_toont_de_nodes_zonder_sleutel(authed):
    """Ronde 31 nr. 2: Gezondheid → homepage zelf heeft de nodes, met vingerafdrukken, nooit de sleutel zelf."""
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        await db.commit()
    finally:
        await agen.aclose()
    r = (await authed.get("/api/health")).json()["nodes"]
    me = [n for n in r["nodes"] if n["deze"]]
    assert len(me) == 1 and me[0]["code"] == codeversie.CONTENT and me[0]["levend"] is True
    assert r["problemen"] == []
    from app.config import get_settings
    assert get_settings().secret_key_file.read_bytes().strip().decode() not in str(r)


async def test_diagnose_heeft_de_nodes(authed):
    """Ronde 31 nr. 3: het diagnosebestand bevat de nodes, zonder de sleutel zelf."""
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        await db.commit()
    finally:
        await agen.aclose()
    data = (await authed.get("/api/diagnose")).json()
    assert [n["name"] for n in data["nodes"]["nodes"]] == [nodesleutel.node_name()]
    from app.config import get_settings
    assert get_settings().secret_key_file.read_bytes().strip().decode() not in str(data)
