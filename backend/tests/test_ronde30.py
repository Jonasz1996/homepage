"""Ronde 30 (BACKLOG.md): auditlog doorzoekbaar en als CSV, Ctrl+K onthoudt, een ClusterForge-sync die stilvalt."""

from sqlalchemy import select

from app.models import AuditLog, User

from .test_buitenaf import _db


async def _log(*rows) -> None:
    agen, db = await _db()
    ids = {u.username: u.id for u in (await db.execute(select(User))).scalars()}
    for action, ip, who in rows:
        db.add(AuditLog(action=action, ip=ip, user_id=ids.get(who), detail={}))
    await db.commit()
    await agen.aclose()


# --- nr. 1: filteren op IP en gebruiker ----------------------------------------------------------------------------

async def test_audit_filter_ip_en_wie(authed):
    await authed.post("/api/users", json={"username": "lezer"})
    await _log(("x_test", "10.9.8.7", "jonas"), ("x_test", "10.9.8.70", "lezer"), ("x_test", "192.168.5.5", "lezer"))
    r = (await authed.get("/api/auth/audit?action=x_test&ip=10.9.8.")).json()["items"]
    assert sorted(a["ip"] for a in r) == ["10.9.8.7", "10.9.8.70"]
    r = (await authed.get("/api/auth/audit?action=x_test&wie=LEZER")).json()["items"]
    assert sorted(a["ip"] for a in r) == ["10.9.8.70", "192.168.5.5"] and {a["user"] for a in r} == {"lezer"}
    r = (await authed.get("/api/auth/audit?action=x_test&wie=lezer&ip=192.")).json()["items"]
    assert [a["ip"] for a in r] == ["192.168.5.5"]
    # Een onbekende naam: niets (niet alles).
    assert (await authed.get("/api/auth/audit?wie=niemand")).json()["items"] == []
    # % en _ zijn gewone tekens, geen jokers.
    assert (await authed.get("/api/auth/audit?action=x_test&ip=%25")).json()["items"] == []


# --- nr. 2: auditlog als CSV ---------------------------------------------------------------------------------------

async def test_audit_csv(authed):
    await _log(("x_csv", "10.1.1.1", "jonas"), ("x_csv", "10.2.2.2", "jonas"))
    r = await authed.get("/api/auth/audit.csv?action=x_csv&ip=10.1.")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="auditlog-' in r.headers["content-disposition"]
    lines = r.text.strip().split("\r\n")
    assert lines[0] == "tijd,wie,wat,ip,details"
    assert len(lines) == 2 and ",jonas,x_csv,10.1.1.1," in lines[1]
    # Het downloaden zelf staat in het log.
    items = (await authed.get("/api/auth/audit?action=export_auditlog")).json()["items"]
    assert items and items[0]["detail"]["regels"] == 1 and items[0]["detail"]["ip"] == "10.1."
