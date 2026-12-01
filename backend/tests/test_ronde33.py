"""Ronde 33: de nodes nog beter in beeld (klok, schijf, VIP) en 2FA dat mislukt door een verkeerde klok."""

from datetime import datetime, timedelta, timezone

import pytest

from app import attention, nodesleutel
from app.models import AppState

from .test_buitenaf import _db


def _n(at, **kw):
    return {"key": "k", "code": "c", "at": at.isoformat(), **kw}


@pytest.mark.echte_klok
async def test_klok_van_de_node(authed):
    """Nr. 1: elke melding meet hoeveel de klok afwijkt van de database; Aandacht boven 30 s."""
    agen, db = await _db()
    try:
        now = datetime.now(timezone.utc)
        nodes = await nodesleutel.report(db, now)
        me = nodes[nodesleutel.node_name()]
        assert isinstance(me["skew"], float) and abs(me["skew"]) < 5
        assert await attention.node_klok(db, now, {}) == []
        st = await db.get(AppState, nodesleutel.KEY)
        st.value = {**st.value, "hp-scheef": _n(now, skew=-95.0),
                    "hp-oud": _n(now - timedelta(hours=5), skew=500.0)}  # te lang stil: telt niet
        await db.flush()
        items = await attention.node_klok(db, now, {})
        assert len(items) == 1 and "hp-scheef (-95 s)" in items[0]["text"] and "hp-oud" not in items[0]["text"]
    finally:
        await agen.aclose()


def test_klok_problemen_grens():
    now = datetime.now(timezone.utc)
    assert nodesleutel.klok_problemen({"a": _n(now, skew=30.0), "b": _n(now, skew=None), "c": _n(now)}, now) == []
    assert "+31 s" in nodesleutel.klok_problemen({"a": _n(now, skew=31.0)}, now)[0]


async def test_schijf_en_load_per_node(authed):
    """Nr. 2: de worker meldt vrije schijf en load; Gezondheid toont ze, alleen als getal."""
    from app.health import selfcheck

    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        await selfcheck.heartbeat(db, datetime.now(timezone.utc))
        await db.commit()
    finally:
        await agen.aclose()
    me = [n for n in (await authed.get("/api/health")).json()["nodes"]["nodes"] if n["deze"]][0]
    assert me["disk_free_gb"] > 0 and 0 < me["disk_free_pct"] <= 100 and me["load"] >= 0


def test_bronnen_alleen_getallen():
    assert nodesleutel._res({"disk_free_gb": "<b>", "disk_free_pct": True, "load": 0.5}) == {
        "disk_free_gb": None, "disk_free_pct": None, "load": 0.5}
    assert nodesleutel._res("rommel") == {"disk_free_gb": None, "disk_free_pct": None, "load": None}


async def test_aandacht_schijf_bijna_vol(authed):
    """Nr. 3: minder dan 10 % of 2 GB vrij op een node die zich recent meldde."""
    now = datetime.now(timezone.utc)
    ok = {"disk_free_gb": 50.0, "disk_free_pct": 60.0, "at": now.isoformat()}
    assert nodesleutel.schijf_problemen({"a": ok}, now) == []
    probs = nodesleutel.schijf_problemen({"a": ok, "b": {**ok, "disk_free_pct": 8.0},
                                          "c": {**ok, "disk_free_gb": 1.5},
                                          "d": {**ok, "disk_free_pct": 1.0, "at": (now - timedelta(hours=3)).isoformat()}},
                                         now)
    assert len(probs) == 1 and "b (50.0 GB, 8.0 %)" in probs[0] and "c (1.5 GB" in probs[0] and "d (" not in probs[0]
    agen, db = await _db()
    try:
        db.add(AppState(key=nodesleutel.RES_KEY, value={"hp-vol": {**ok, "disk_free_pct": 3.0}}))
        await db.flush()
        items = await attention.node_schijf(db, now, {})
        assert len(items) == 1 and items[0]["level"] == "err" and "hp-vol" in items[0]["text"]
    finally:
        await agen.aclose()


def test_vip_houder_gemarkeerd():
    """Ronde 33 nr. 4: de node met de VIP (uit de sync van ClusterForge) is gemarkeerd, ook met domein of hoofdletters."""
    now = datetime.now(timezone.utc)
    at = now.isoformat()
    nodes = {"node1": {"at": at, "code": "a"}, "node2": {"at": at, "code": "a"}}
    vip = nodesleutel.vip_houders({"vip": {"c1": "Node2.jbogaert.be", "c2": "", "c3": 5}})
    assert vip == {"node2"}
    rows = {r["name"]: r["vip"] for r in nodesleutel.overzicht(nodes, now, {}, vip=vip)["nodes"]}
    assert rows == {"node1": False, "node2": True}
    assert nodesleutel.vip_houders(None) == set()
    assert nodesleutel.vip_houders({"vip": "rommel"}) == set()


async def _zet_skew(skew):
    agen, db = await _db()
    try:
        st = await db.get(AppState, nodesleutel.KEY)
        now = datetime.now(timezone.utc).isoformat()
        value = {nodesleutel.node_name(): {"at": now, "skew": skew}}
        if st:
            st.value = value
        else:
            db.add(AppState(key=nodesleutel.KEY, value=value))
        await db.commit()
    finally:
        await agen.aclose()


async def test_login_totp_fout_met_klokhint(authed):
    """Ronde 33 nr. 6: een foute 2FA-code bij een node met een verkeerde klok zegt dat erbij; anders niet."""
    from .conftest import PASSWORD

    await authed.post("/api/auth/logout")
    body = {"username": "jonas", "password": PASSWORD, "code": "000000"}
    await _zet_skew(2.0)
    r = await authed.post("/api/auth/login", json=body)
    assert r.status_code == 401 and r.json()["detail"] == "2FA-code klopt niet"
    await _zet_skew(-95.0)
    r = await authed.post("/api/auth/login", json=body)
    assert r.status_code == 401
    assert "loopt 95 s achter" in r.json()["detail"] and nodesleutel.node_name() in r.json()["detail"]
    # Zonder juist wachtwoord nooit iets over de klok.
    r = await authed.post("/api/auth/login", json={**body, "password": "fout-wachtwoord"})
    assert "klok" not in r.text


async def test_nodes_lekken_niets(authed):
    """Ronde 33 nr. 7: de nodes in /api/health en de diagnose bevatten nooit secret.key of het versleutelde client
    secret, geven ingestuurde tekst in de bronnen niet door, en de VIP alleen als ja/nee (niet de naam uit ClusterForge)."""
    from app.config import get_settings
    from app.security import encrypt

    blob = encrypt("geheim-client-secret")
    agen, db = await _db()
    try:
        oidc = await db.get(AppState, "oidc")
        if oidc:
            oidc.value = {**oidc.value, "client_secret": blob}
        else:
            db.add(AppState(key="oidc", value={"client_secret": blob}))
        await nodesleutel.report(db)
        at = datetime.now(timezone.utc).isoformat()
        rs = await db.get(AppState, nodesleutel.RES_KEY)
        bad = {nodesleutel.node_name(): {"at": at, "disk_free_gb": "<img src=x onerror=alert(1)>", "load": True}}
        if rs:
            rs.value = bad
        else:
            db.add(AppState(key=nodesleutel.RES_KEY, value=bad))
        cf = await db.get(AppState, "clusterforge_beheer")
        vip = {"vip": {"c": nodesleutel.node_name() + ".geheim-domein.lan"}}
        if cf:
            cf.value = {**cf.value, **vip}
        else:
            db.add(AppState(key="clusterforge_beheer", value=vip))
        await db.commit()
    finally:
        await agen.aclose()
    key = get_settings().secret_key_file.read_bytes().strip().decode()
    for url in ("/api/health", "/api/diagnose"):
        r = await authed.get(url)
        assert r.status_code == 200, url
        assert key not in r.text and blob not in r.text and "geheim-client-secret" not in r.text, url
        assert "onerror" not in r.text and "geheim-domein" not in r.text, url
    rows = (await authed.get("/api/health")).json()["nodes"]["nodes"]
    me = next(n for n in rows if n["deze"])
    assert me["vip"] is True and me["disk_free_gb"] is None and me["load"] is None and me["oidc"] == "ok"


async def test_nodes_niet_zonder_login(client):
    """Ronde 33 nr. 7: zonder sessie geen nodes, geen klok, geen bronnen."""
    for url in ("/api/health", "/api/diagnose"):
        assert (await client.get(url)).status_code in (401, 403), url
