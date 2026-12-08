"""Ronde 26: nachtrust voor ntfy en Web Push, certificaatdrempel per check, toegankelijkheid."""
from datetime import datetime, timedelta, timezone

from app.monitoring import ntfy
from app.monitoring.push import TZ

from .test_ntfy import FakeNtfy, _enable, _notify, _run


def _utc(hour: int) -> datetime:
    return datetime.now(TZ).replace(hour=hour, minute=30).astimezone(timezone.utc)


def test_in_night():
    cfg = {"nacht_van": 23, "nacht_tot": 7}
    assert ntfy.in_night(cfg, _utc(23)) and ntfy.in_night(cfg, _utc(2)) and not ntfy.in_night(cfg, _utc(7))
    assert not ntfy.in_night(cfg, _utc(12))
    day = {"nacht_van": 1, "nacht_tot": 5}
    assert ntfy.in_night(day, _utc(3)) and not ntfy.in_night(day, _utc(5)) and not ntfy.in_night(day, _utc(0))
    assert not ntfy.in_night({}, _utc(3)) and not ntfy.in_night({"nacht_van": 3, "nacht_tot": 3}, _utc(3))


async def test_nachtrust_alleen_rood(authed):
    """Nachtrust: alleen rood (prioriteit 4) meteen; oranje wacht tot na de nacht en komt dan alsnog (centraal
    meldingsysteem 8/12: alleen eigen meldingen, niet meer de diensten)."""
    hour = datetime.now(TZ).hour
    cfg = await _enable(authed, nacht_van=hour, nacht_tot=(hour + 2) % 24)
    assert (cfg["nacht_van"], cfg["nacht_tot"]) == (hour, (hour + 2) % 24)
    fake = FakeNtfy()
    now = datetime.now(timezone.utc)
    await _run(fake, now)
    await _notify(title="IP op dreigingslijst", level="err", source="beveiliging", key="dreiging:x")
    await _notify(title="Nieuwe open poort", level="warn", source="beveiliging", key="wan:poort:1")
    await _run(fake, now)
    assert [m["title"] for m in fake.sent] == ["Homepage: IP op dreigingslijst"]
    # Na de nacht komt het oranje alsnog.
    await _run(fake, now + timedelta(hours=3))
    assert [m["title"] for m in fake.sent] == ["Homepage: IP op dreigingslijst", "Homepage: Nieuwe open poort"]
    # Zonder nachtrust komt oranje meteen.
    await _enable(authed)
    await _notify(title="Nog een poort", level="warn", source="beveiliging", key="wan:poort:2")
    await _run(fake, now)
    assert fake.sent[-1]["title"] == "Homepage: Nog een poort"


async def test_nachtrust_validatie(authed):
    base = {"aan": True, "url": "https://ntfy.example", "topic": "t"}
    for bad in ({"nacht_van": 23}, {"nacht_van": 5, "nacht_tot": 5}, {"nacht_van": 24, "nacht_tot": 7},
                {"nacht_van": -1, "nacht_tot": 7}):
        assert (await authed.put("/api/ntfy", json={**base, **bad})).status_code == 422, bad
    assert (await authed.put("/api/ntfy", json={**base, "nacht_van": 23, "nacht_tot": 7})).status_code == 200
    assert (await authed.put("/api/ntfy", json=base)).json()["nacht_van"] is None


async def test_webpush_volgt_nachtrust(authed):
    from .test_webpush import A, Phone, PushService, _subscribe
    from .test_webpush import _notify as wp_notify
    from .test_webpush import _run as wp_run
    a = Phone(A)
    await _subscribe(authed, a, "alles", "info")
    h = datetime.now(TZ).hour
    await _enable(authed, nacht_van=h, nacht_tot=(h + 1) % 24)
    await wp_notify({"title": "NAS down", "level": "err", "source": "monitor"},
                    {"title": "Schijf 85% vol", "level": "warn", "source": "capaciteit"},
                    {"title": "Login vanaf nieuw IP", "level": "warn", "source": "auth"},
                    {"title": "Weekrapport", "level": "info", "source": "rapport"})
    svc = PushService([a])
    await wp_run(svc)
    assert sorted(m["title"] for m in svc.to(a)) == ["NAS down", "Weekrapport"]
    # Overdag (geen nachtrust meer) komt oranje weer meteen.
    await _enable(authed, nacht_van=None, nacht_tot=None)
    await wp_notify({"title": "Schijf 90% vol", "level": "warn", "source": "capaciteit"})
    await wp_run(svc)
    assert svc.to(a)[-1]["title"] == "Schijf 90% vol"


def test_cert_days_default_and_custom():
    from app.monitoring.engine import cert_days
    assert cert_days(None) == 14 and cert_days({"cert_days": 30}) == 30 and cert_days({"cert_days": 2}) == 14


async def test_certificaatdrempel_per_check(authed):
    from datetime import timedelta

    from sqlalchemy import select

    from app.models import Notification
    from app.models import Service as Svc
    from app.monitoring.checks import Outcome
    from app.monitoring.engine import record

    from .test_ntfy import _db
    page = (await authed.post("/api/pages", json={"name": "c"})).json()
    group = (await authed.post("/api/groups", json={"page_id": page["id"], "name": "g"})).json()
    out = {}
    for name, extra in (("Dertig", {"cert_days": 30}), ("Standaard", {})):
        r = await authed.post("/api/services", json={"group_id": group["id"], "name": name,
                                                     "check": {"type": "http", "target": "https://x.example", **extra}})
        assert r.status_code == 201, r.text
        out[name] = r.json()["id"]
    r = await authed.post("/api/services", json={"group_id": group["id"], "name": "Fout",
                                                 "check": {"type": "http", "target": "https://x.example",
                                                           "cert_days": 200}})
    assert r.status_code == 422
    now = datetime.now(timezone.utc)
    agen, db = await _db()
    for sid in out.values():
        await record(db, await db.get(Svc, sid), Outcome(True, 10.0, 200, cert_expires=now + timedelta(days=20)), now)
    await db.commit()
    titles = [n.title for n in (await db.execute(select(Notification))).scalars()]
    await agen.aclose()
    assert any("Dertig" in t and "Certificaat" in t for t in titles)
    assert not any("Standaard" in t and "Certificaat" in t for t in titles)
    items = (await authed.get("/api/attention")).json()
    items = items.get("items", items) if isinstance(items, dict) else items
    names = " ".join(i.get("title", "") for i in items)
    assert "Certificaat van Dertig" in names and "Certificaat van Standaard" not in names


# --- SSO-principe (Jonas, 2026-12-01): SSO is een toevoeging; lokale login blijft; nooit vanzelf koppelen --------------

FWD_USER = "X-authentik-username"


async def test_forward_auth_koppelt_nooit_vanzelf_op_naam(authed):
    from sqlalchemy import func, select

    from app.models import User

    from .test_ntfy import _db
    r = await authed.put("/api/auth/forward/settings", json={"enabled": True})
    secret = r.json()["secret"]
    agen, db = await _db()
    before = (await db.execute(select(func.count()).select_from(User))).scalar_one()
    await agen.aclose()
    authed.cookies.clear()
    h = {"X-Homepage-Forward-Secret": secret}
    # Zelfde naam als het lokale account, maar niet gekoppeld: geen toegang, en ook geen nieuw account.
    r = await authed.post("/api/auth/forward", headers={**h, FWD_USER: "jonas"})
    assert r.status_code == 403 and "gekoppeld" in r.json()["detail"]
    r = await authed.post("/api/auth/forward", headers={**h, FWD_USER: "nieuweling"})
    assert r.status_code == 403
    agen, db = await _db()
    assert (await db.execute(select(func.count()).select_from(User))).scalar_one() == before
    await agen.aclose()
    # Lokaal inloggen werkt gewoon; de geweigerde naam staat in de instellingen, om expliciet te koppelen.
    from .test_authentik_buiten import _login
    await _login(authed)
    cfg = (await authed.get("/api/auth/forward/settings")).json()
    assert cfg["geweigerd"]["name"] == "nieuweling" and cfg["me"] == "jonas"
    assert (await authed.put("/api/auth/forward/settings", json={"enabled": True, "users": {"jonas": "jonas"}})
            ).status_code == 200
    authed.cookies.clear()
    r = await authed.post("/api/auth/forward", headers={**h, FWD_USER: "jonas"})
    assert r.status_code == 200 and r.json()["username"] == "jonas"


async def test_lokale_login_blijft_werken_met_sso_aan(authed, monkeypatch):
    """Met OIDC en forward-auth aan, thuis en van buitenaf, in elke stand van aanmelden: wachtwoord + 2FA werkt."""
    from app import zonderlogin

    from .test_authentik_buiten import CF, _login, _oidc
    await _oidc()
    assert (await authed.put("/api/auth/forward/settings", json={"enabled": True})).status_code == 200
    for mode in ("uit", "thuis", "overal"):
        monkeypatch.setattr(zonderlogin, "DEFAULT", mode)
        for headers in (None, CF):
            authed.cookies.clear()
            await _login(authed, headers)
            assert (await authed.get("/api/auth/state", headers=headers or {})).json()["mfa_ok"] is True


def test_migratie_maakt_bestaande_naamkoppeling_expliciet():
    import importlib.util
    import json
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).parents[1] / "alembic" / "versions" / "0034_forward_auth_koppeling.py"
    spec = importlib.util.spec_from_file_location("m0034", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def run(value):
        eng = sa.create_engine("sqlite://")
        with eng.begin() as conn:
            conn.execute(sa.text("CREATE TABLE app_state (key VARCHAR(100) PRIMARY KEY, value JSON)"))
            if value is not None:
                conn.execute(sa.text("INSERT INTO app_state VALUES ('forward_auth', :v)"), {"v": json.dumps(value)})
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()
            row = conn.execute(sa.text("SELECT value FROM app_state")).first()
        return json.loads(row[0]) if row and isinstance(row[0], str) else (row[0] if row else None)

    assert run(None) is None
    last = {"at": "2026-11-30T10:00:00+00:00", "name": "Jonas", "user": "jonas", "group": None}
    assert run({"enabled": True, "last": last})["users"] == {"jonas": "jonas"}
    # Via een groep of een andere naam: niets vanzelf.
    assert "users" not in run({"enabled": True, "last": {**last, "group": "admins"}})
    assert run({"users": {"ak": "jonas"}, "last": {**last, "name": "iemand"}})["users"] == {"ak": "jonas"}


async def test_validatie_en_kijker(authed):
    """Ronde 26 nr. 7: foute uren of dagen geven 422; een kijker kan nachtrust, drempel en koppelingen niet wijzigen."""
    from .test_alleen_lezen import _kijker
    base = {"aan": True, "url": "https://ntfy.example", "topic": "t"}
    for bad in ({"nacht_van": "elf", "nacht_tot": 7}, {"nacht_van": 22.5, "nacht_tot": 7}, {"nacht_tot": 7}):
        assert (await authed.put("/api/ntfy", json={**base, **bad})).status_code == 422, bad
    page = (await authed.post("/api/pages", json={"name": "v"})).json()
    group = (await authed.post("/api/groups", json={"page_id": page["id"], "name": "g"})).json()
    for days in (3, 0, 91, "veel"):
        r = await authed.post("/api/services", json={"group_id": group["id"], "name": "x",
                                                     "check": {"type": "http", "target": "https://x.example",
                                                               "cert_days": days}})
        assert r.status_code == 422, days
    c, _ = await _kijker(authed)
    try:
        assert (await c.put("/api/ntfy", json={**base, "nacht_van": 23, "nacht_tot": 7})).status_code == 403
        assert (await c.put("/api/auth/forward/settings", json={"enabled": True, "users": {"x": "huisgenoot"}})
                ).status_code == 403
        assert (await c.get("/api/auth/forward/settings")).status_code == 403
    finally:
        await c.aclose()
