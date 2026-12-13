"""Ronde 31: meer nodes in één oogopslag (versie, sleutel, client secret), het auditlog op datum, en kleinigheden."""

from datetime import datetime, timedelta, timezone

import pytest

from app import attention, codeversie, nodesleutel
from app.models import AppState

from .test_buitenaf import _db
from .test_later_oidc import SETTINGS, provider  # noqa: F401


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


@pytest.mark.echte_klok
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


async def test_dagelijkse_controle_van_het_client_secret(authed, provider, monkeypatch):  # noqa: F811
    """Ronde 31 nr. 4: de worker vraagt elke dag of het secret nog klopt; Aandacht als Authentik het weigert."""
    from app.routers import oidc as oidc_router

    monkeypatch.setattr(oidc_router, "SECRET_RETRY_S", 0)

    async def run():
        agen, db = await _db()
        try:
            out = await oidc_router.daily_secret_check(db)
            return out, await attention.oidc_secret(db, datetime.now(timezone.utc), {})
        finally:
            await agen.aclose()

    assert await run() == (None, [])  # nog niets ingesteld
    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    out, items = await run()
    assert out["secret"] == "ok" and items == []
    bad = {**SETTINGS, "client_secret": "nieuw-in-authentik"}
    assert (await authed.put("/api/auth/oidc/settings", json=bad)).status_code == 200
    out, items = await run()
    # Test 13/12: zonder bekende redirect-URI kan invalid_client ook over de URI gaan: geen vals alarm.
    assert out["secret"] == "onbekend" and items == []
    # Met de basis-URL uit het venster (of na een login via https) wel.
    assert (await authed.put("/api/auth/oidc/settings",
                             json={**bad, "redirect_base": "https://dash.example.com"})).status_code == 200
    out, items = await run()
    assert out["secret"] == "fout" and len(items) == 1 and items[0]["level"] == "err"
    assert provider.form is None  # nooit een echte token-uitwisseling
    # Authentik uit: niets na te gaan, het punt verdwijnt.
    assert (await authed.put("/api/auth/oidc/settings", json={**SETTINGS, "enabled": False})).status_code == 200
    assert await run() == (None, [])


async def test_aandacht_bij_een_redirect_uri_over_http(authed, provider):  # noqa: F811
    """Ronde 31 nr. 5: een login via Authentik met een http-redirect-URI staat in Aandacht; over https verdwijnt het."""
    async def items():
        agen, db = await _db()
        try:
            return await attention.oidc_redirect_http(db, datetime.now(timezone.utc), {})
        finally:
            await agen.aclose()

    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    assert await items() == []
    assert (await authed.get("/api/auth/oidc/start")).status_code == 303  # de testclient: http://test
    got = await items()
    assert len(got) == 1 and "http://test/api/auth/oidc/callback" in got[0]["text"]
    s = {**SETTINGS, "redirect_base": "https://homepage.example.com"}
    assert (await authed.put("/api/auth/oidc/settings", json=s)).status_code == 200
    assert (await authed.get("/api/auth/oidc/start")).status_code == 303
    assert await items() == []


async def test_auditlog_van_en_tot(authed):
    """Ronde 31 nr. 6: van en tot, allebei inbegrepen, ook in de CSV; een ongeldige datum geeft 422."""
    from app.config import tzinfo
    from app.models import AuditLog

    tz = tzinfo()
    agen, db = await _db()
    try:
        for d, act in (("2026-01-09", "r31_oud"), ("2026-01-10", "r31_begin"), ("2026-01-12", "r31_eind"),
                       ("2026-01-13", "r31_nieuw")):
            db.add(AuditLog(action=act, ts=datetime.fromisoformat(d + "T12:00:00").replace(tzinfo=tz), detail={}))
        # 23:59 lokale tijd op de laatste dag telt nog mee.
        db.add(AuditLog(action="r31_laat", ts=datetime.fromisoformat("2026-01-12T23:59:00").replace(tzinfo=tz),
                        detail={}))
        await db.commit()
    finally:
        await agen.aclose()
    r = (await authed.get("/api/auth/audit", params={"action": "r31_", "van": "2026-01-10", "tot": "2026-01-12"})).json()
    assert sorted(i["action"] for i in r["items"]) == ["r31_begin", "r31_eind", "r31_laat"]
    r = (await authed.get("/api/auth/audit", params={"action": "r31_", "van": "2026-01-13"})).json()
    assert [i["action"] for i in r["items"]] == ["r31_nieuw"]
    csv = await authed.get("/api/auth/audit.csv", params={"action": "r31_", "tot": "2026-01-09"})
    assert csv.status_code == 200 and csv.text.count("r31_") == 1 and "r31_oud" in csv.text
    assert (await authed.get("/api/auth/audit", params={"van": "gisteren"})).status_code == 422
    assert (await authed.get("/api/auth/audit", params={"van": "2026-13-45"})).status_code == 422


# --- nr. 8: security ----------------------------------------------------------------------------------------------

async def test_nodes_en_testknop_niet_voor_kijker_of_token(authed):
    from .test_alleen_lezen import _kijker
    from .test_ronde27 import _bare

    tok = (await authed.post("/api/tokens", json={"name": "lees-r31"})).json()["token"]
    async with _bare() as c:
        for method, url in (("GET", "/api/health"), ("GET", "/api/diagnose"), ("POST", "/api/auth/oidc/test"),
                            ("GET", "/api/auth/audit?van=2026-01-01")):
            r = await c.request(method, url, headers={"Authorization": f"Bearer {tok}"})
            assert r.status_code in (401, 403), (url, r.status_code)
    kijker, _ = await _kijker(authed)
    try:
        for method, url in (("GET", "/api/health"), ("GET", "/api/diagnose"), ("POST", "/api/auth/oidc/test")):
            assert (await kijker.request(method, url)).status_code == 403, url
    finally:
        await kijker.aclose()


async def test_datumfilter_begrensd(authed):
    for q in ("van=0001-01-01&tot=9999-12-31", "van=2026-02-01&tot=2026-01-01", "tot=0001-01-01"):
        assert (await authed.get(f"/api/auth/audit?{q}")).status_code == 200, q
        assert (await authed.get(f"/api/auth/audit.csv?{q}")).status_code == 200, q
    assert (await authed.get("/api/auth/audit?van=" + "9" * 5000)).status_code == 422


def test_nodes_lekken_geen_vreemde_velden():
    """Een node-record met extra velden (een oudere of gemanipuleerde stand) geeft alleen de bekende velden door."""
    now = datetime.now(timezone.utc)
    nodes = {"hp1": {**_n("c1", now), "geheim": "s3cret", "key": "aaa"}}
    out = nodesleutel.overzicht(nodes, now, {})
    assert "s3cret" not in str(out) and set(out["nodes"][0]) == {
        "name", "deze", "code", "started", "key", "oidc", "at", "stale", "levend", "worker", "skew", "disk_free_gb", "disk_free_pct", "load", "vip"}
