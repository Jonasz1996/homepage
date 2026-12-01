"""Ronde 32: meer over de nodes (worker, vergeten, auditlog per node), het auditlog bewaren, Authentik."""

from datetime import datetime, timedelta, timezone

from app import nodesleutel
from app.health import selfcheck
from app.models import AppState

from .test_buitenaf import _db
from .test_later_oidc import SETTINGS, provider  # noqa: F401


async def test_worker_meldt_zich_per_node(authed):
    """Nr. 1: elke heartbeat zet de worker van deze node in worker_nodes; Gezondheid toont het bij de node."""
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        now = datetime.now(timezone.utc)
        st = AppState(key=nodesleutel.WORKER_KEY, value={"weg": (now - timedelta(days=30)).isoformat()})
        db.add(st)
        await db.flush()
        await selfcheck.heartbeat(db, now)
        await db.commit()
        beats = (await db.get(AppState, nodesleutel.WORKER_KEY)).value
        assert set(beats) == {nodesleutel.node_name()}  # een node die al 30 dagen niets meldde, is weg
    finally:
        await agen.aclose()
    me = [n for n in (await authed.get("/api/health")).json()["nodes"]["nodes"] if n["deze"]][0]
    assert me["worker"]


async def test_auditlog_onthoudt_de_node(authed):
    """Nr. 2: elke regel krijgt de node die het verzoek afhandelde, in de API en in de CSV."""
    await authed.get("/api/auth/audit.csv")  # schrijft zelf een regel export_auditlog
    r = (await authed.get("/api/auth/audit", params={"action": "export_auditlog"})).json()["items"]
    assert r and r[0]["node"] == nodesleutel.node_name()
    lines = (await authed.get("/api/auth/audit.csv", params={"action": "export_auditlog"})).text.splitlines()
    assert lines[0] == "tijd,wie,wat,ip,details,node" and lines[1].endswith("," + nodesleutel.node_name())


async def test_node_vergeten(authed):
    """Nr. 3: een node die weg is, meteen uit de tabel; niet de eigen node; in het auditlog."""
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        st = await db.get(AppState, nodesleutel.KEY)
        st.value = {**st.value, "hp-weg": {"key": "x", "at": datetime.now(timezone.utc).isoformat()}}
        db.add(AppState(key=nodesleutel.WORKER_KEY, value={"hp-weg": datetime.now(timezone.utc).isoformat()}))
        await db.commit()
    finally:
        await agen.aclose()
    assert (await authed.delete("/api/health/nodes/hp-weg")).status_code == 200
    names = [n["name"] for n in (await authed.get("/api/health")).json()["nodes"]["nodes"]]
    assert names == [nodesleutel.node_name()]
    assert (await authed.delete("/api/health/nodes/hp-weg")).status_code == 404
    assert (await authed.delete(f"/api/health/nodes/{nodesleutel.node_name()}")).status_code == 409
    r = (await authed.get("/api/auth/audit", params={"action": "node_vergeten"})).json()["items"]
    assert r[0]["detail"] == {"node": "hp-weg"}


async def test_authentik_toont_de_laatste_controle(authed, provider):  # noqa: F811
    """Nr. 4: ⚿ → authentik toont wanneer en met welk resultaat de worker het secret laatst naging."""
    from app.routers import oidc as oidc_router

    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    assert (await authed.get("/api/auth/oidc/settings")).json()["secret_check"] is None
    agen, db = await _db()
    try:
        await oidc_router.daily_secret_check(db)
    finally:
        await agen.aclose()
    got = (await authed.get("/api/auth/oidc/settings")).json()["secret_check"]
    assert got["secret"] == "ok" and got["at"] and got["error"] is None


async def test_auditlog_bewaartermijn(authed):
    """Nr. 5: instelbaar tussen 30 dagen en 10 jaar; de opruimbeurt van de worker volgt het."""
    from app.models import AuditLog
    from app.monitoring import engine

    assert (await authed.get("/api/auth/audit/bewaren")).json() == {"dagen": 365, "min": 30, "max": 3650}
    for bad in (29, 3651, "veel"):
        assert (await authed.put("/api/auth/audit/bewaren", json={"dagen": bad})).status_code == 422
    assert (await authed.put("/api/auth/audit/bewaren", json={"dagen": 60})).json()["dagen"] == 60
    agen, db = await _db()
    try:
        now = datetime.now(timezone.utc)
        db.add(AuditLog(action="r32_oud", ts=now - timedelta(days=61), detail={}))
        db.add(AuditLog(action="r32_jong", ts=now - timedelta(days=59), detail={}))
        await db.commit()
        await engine.housekeeping(db)
        await db.commit()
    finally:
        await agen.aclose()
    left = [i["action"] for i in (await authed.get("/api/auth/audit", params={"action": "r32_"})).json()["items"]]
    assert left == ["r32_jong"]
    r = (await authed.get("/api/auth/audit", params={"action": "audit_bewaren"})).json()["items"]
    assert r[0]["detail"] == {"van": 365, "naar": 60}


async def test_mislukte_login_noemt_de_node(authed, provider):  # noqa: F811
    """Nr. 6: met meer nodes zegt een technische fout bij de login via Authentik op welke node het misliep."""
    import httpx

    from .test_later_oidc import _login, _target

    assert (await authed.put("/api/auth/oidc/settings", json=SETTINGS)).status_code == 200
    provider.token_response = httpx.Response(500, text="kapot")
    await authed.post("/api/auth/logout")
    err = _target(await _login(authed, provider))[1]["login_error"]
    assert "Token ophalen mislukt" in err and "op node" not in err  # één node: niets extra
    agen, db = await _db()
    try:
        await nodesleutel.report(db)
        st = await db.get(AppState, nodesleutel.KEY)
        st.value = {**st.value, "hp2": {"key": "x", "at": datetime.now(timezone.utc).isoformat()}}
        await db.commit()
    finally:
        await agen.aclose()
    err = _target(await _login(authed, provider))[1]["login_error"]
    assert err.endswith(f"(op node {nodesleutel.node_name()})")


# --- nr. 7: security ----------------------------------------------------------------------------------------------

async def test_vergeten_en_bewaren_alleen_voor_een_beheerder(authed):
    from .test_alleen_lezen import _kijker
    from .test_ronde27 import _bare

    calls = (("DELETE", "/api/health/nodes/hp-x", None), ("PUT", "/api/auth/audit/bewaren", {"dagen": 30}),
             ("GET", "/api/auth/audit/bewaren", None))
    tok = (await authed.post("/api/tokens", json={"name": "lees-r32"})).json()["token"]
    async with _bare() as c:
        for method, url, body in calls:
            r = await c.request(method, url, json=body, headers={"Authorization": f"Bearer {tok}"})
            assert r.status_code in (401, 403), (url, r.status_code)
    kijker, _ = await _kijker(authed)
    try:
        for method, url, body in calls:
            assert (await kijker.request(method, url, json=body)).status_code == 403, url
    finally:
        await kijker.aclose()
    # Niets veranderd: nog altijd een jaar.
    assert (await authed.get("/api/auth/audit/bewaren")).json()["dagen"] == 365


async def test_rare_waarden_in_de_stand(authed):
    """Een kapotte of gemanipuleerde stand in de database breekt Gezondheid en de bewaartermijn niet."""
    agen, db = await _db()
    try:
        db.add(AppState(key=nodesleutel.WORKER_KEY, value={"hp": "geen datum"}))
        db.add(AppState(key="audit_bewaren", value={"dagen": "veel"}))
        await db.commit()
    finally:
        await agen.aclose()
    assert (await authed.get("/api/health")).status_code == 200
    assert (await authed.get("/api/auth/audit/bewaren")).json()["dagen"] == 365


async def test_nodenaam_in_de_url_veilig(authed):
    for name in ("..", "%2e%2e%2fapi", "a" * 500, "<script>"):
        assert (await authed.delete(f"/api/health/nodes/{name}")).status_code in (404, 405)
