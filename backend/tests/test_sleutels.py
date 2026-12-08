"""Plugin API-sleutels en verbruik (Jonas, 2026-12-08): sleutels gemaskeerd, geldig of niet, verbruik tegenover het
quotum en de vervaldatum, zonder zelf iets bij de diensten op te vragen."""

import json
from datetime import datetime, timedelta, timezone

from app import secapi
from app.db import ensure_state, get_db
from app.main import app
from app.models import ApiConnection
from app.routers import sleutels
from app.security import encrypt, encrypt_json


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _setup(now: datetime, *, ab_used: int = 3, cs_refused: bool = False, expires: datetime | None = None) -> None:
    agen, db = await _db()
    await secapi.save_cfg(db, "ipreputatie", {"crowdsec_quotum": 30, "abuseipdb_quotum": 10},
                          {"crowdsec_key": "cs-geheim-1234", "abuseipdb_key": "ab-geheim-5678"})
    for _ in range(ab_used):
        await secapi.record(db, "abuseipdb", ok=True, limiet={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "997"},
                            now=now)
    await secapi.record(db, "crowdsec-cti", ok=not cs_refused, geldig=False if cs_refused else None,
                        fout="sleutel geweigerd (403)" if cs_refused else None, now=now)
    await secapi.record(db, "shodan-internetdb", ok=True, now=now)
    a = ApiConnection(name="Cloudflare", kind="cloudflared", url="https://api.cloudflare.com/client/v4",
                      secrets=encrypt_json({"token": "cf-tunnel-token-abcd", "password": "wachtwoord-geheim"}))
    db.add(a)
    db.add(ApiConnection(name="Zonder sleutel", kind="rest", url="http://192.168.0.9"))
    await db.flush()
    st = await ensure_state(db, "token_expiry", {})
    st.value = {"at": now.isoformat(), "apis": {str(a.id): {"name": "Cloudflare", "kind": "cloudflared", "told": {},
                "tokens": [{"label": "token", "expires": (expires.isoformat() if expires else None),
                            "never": expires is None, "error": None}]}}}
    z = await ensure_state(db, "zoeken", {})
    z.value = {"brave_enc": encrypt("brave-geheim-9999")}
    await db.commit()
    await agen.aclose()


async def test_overzicht(authed):
    now = datetime.now(timezone.utc)
    await _setup(now, expires=now + timedelta(days=200))
    r = await authed.get("/api/sleutels")
    assert r.status_code == 200
    text = r.text
    for secret in ("cs-geheim", "ab-geheim", "cf-tunnel-token", "wachtwoord", "brave-geheim"):
        assert secret not in text
    d = r.json()
    rows = {x["dienst"]: x for x in d["diensten"]}
    ab = rows["abuseipdb"]
    assert ab["sleutel"] == "••••5678" and ab["status"] == "ok" and ab["geldig"] is True
    assert ab["vandaag"] == 3 and ab["quotum"] == 10 and ab["per"] == "dag" and ab["over"] == 7
    cs = rows["crowdsec-cti"]
    assert cs["sleutel"] == "••••1234" and cs["per"] == "maand" and cs["quotum"] == 30 and cs["maand"] == 1
    sh = rows["shodan-internetdb"]
    assert sh["sleutel"] == "" and not sh["sleutel_mogelijk"] and sh["vandaag"] == 1 and sh["maand"] == 1
    # Plugin bans staat aan maar zonder sleutel: geen sleutel.
    assert rows["crowdsec-lapi"]["status"] == "geen sleutel"
    assert d["brave"]["sleutel"] == "••••9999"
    assert len(d["apis"]) == 1
    cf = d["apis"][0]
    assert {k["naam"]: k["masker"] for k in cf["sleutels"]} == {"password": "••••", "token": "••••abcd"}
    assert cf["geldig"] is True and cf["verloopt"]
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(i for i in w if i["key"] == "beveiliging")["rows"] if r["w"] == "sleutels")
    assert row["level"] == "ok" and row["s"] == "4 sleutel(s) in orde"


async def test_problemen(authed):
    now = datetime.now(timezone.utc)
    await _setup(now, ab_used=9, cs_refused=True, expires=now + timedelta(days=5))
    d = (await authed.get("/api/sleutels")).json()
    rows = {x["dienst"]: x for x in d["diensten"]}
    assert rows["crowdsec-cti"]["status"] == "geweigerd" and rows["crowdsec-cti"]["geldig"] is False
    assert rows["abuseipdb"]["over"] == 1
    err, warn = sleutels.problems(d)
    assert err == ["CrowdSec CTI geweigerd"]
    assert "AbuseIPDB 9/10 per dag" in warn and any(w.startswith("Cloudflare verloopt over") for w in warn)
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(i for i in w if i["key"] == "beveiliging")["rows"] if r["w"] == "sleutels")
    assert row["level"] == "err" and "CrowdSec CTI geweigerd" in row["s"]
    assert "geheim" not in json.dumps(w)


def test_token_state():
    s = sleutels._token_state({"tokens": [{"label": "token", "expires": None, "never": False,
                                           "error": "Cloudflare antwoordt 401"}]})
    assert s["geldig"] is False and s["fout"]
    s = sleutels._token_state({"tokens": [{"label": "token", "expires": None, "never": False, "error": "time-out"}]})
    assert s["geldig"] is None
    assert sleutels._token_state(None)["geldig"] is None


async def test_plugin_uit(authed):
    assert (await authed.put("/api/plugins/sleutels", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/sleutels")).status_code == 404


async def test_meldingen_met_probleem_id(authed):
    """Centraal meldingsysteem (8/12): sleutel geweigerd (rood) en quotum bijna op (oranje) als probleem met een vaste
    ID, één keer, en "Opgelost" met dezelfde ID als het voorbij is. Nooit de sleutel in de melding."""
    from sqlalchemy import select

    from app.models import Notification

    now = datetime.now(timezone.utc)
    await _setup(now, ab_used=9, cs_refused=True)

    async def run(at):
        agen, db = await _db()
        await sleutels.worker_round(db, at)
        await db.commit()
        out = [(n.level, n.push_key, n.recovers, n.title, n.body or "") for n in (await db.execute(
            select(Notification).where(Notification.source == "beveiliging").order_by(Notification.id))).scalars()]
        await agen.aclose()
        return out

    notes = await run(now)
    assert {(lv, k) for lv, k, *_ in notes} == {("err", "sleutels:geweigerd:crowdsec-cti"),
                                                ("warn", "sleutels:quotum:abuseipdb")}
    assert "geheim" not in json.dumps(notes) and "1234" not in json.dumps(notes)
    assert len(await run(now)) == 2  # niet opnieuw
    agen, db = await _db()
    await secapi.record(db, "crowdsec-cti", ok=True, geldig=True, now=now + timedelta(days=1))
    await db.commit()
    await agen.aclose()
    notes = await run(now + timedelta(days=1))  # een nieuwe dag: het dagquotum is weer vrij
    assert {(lv, k, r) for lv, k, r, *_ in notes[2:]} == {("ok", "sleutels:geweigerd:crowdsec-cti", "err"),
                                                          ("ok", "sleutels:quotum:abuseipdb", "warn")}
