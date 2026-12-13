"""ntfy volgens het centrale meldingsysteem (8/12): alleen eigen, functionele meldingen (geen infra), vaste probleem-ID
met "Opgelost", herhalingen gebundeld, de prioriteitentabel, het optionele dagoverzicht, en wat er gebeurt als ntfy faalt."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.db import get_db
from app.deps import notify
from app.main import app
from app.models import AppState, Group, Notification, Page, Service
from app.monitoring import ntfy
from app.monitoring.push import TZ
from app.routers import ntfy as ntfy_router
from app.security import decrypt


class FakeNtfy:
    def __init__(self, status: int = 200, seq_ok: bool = True):
        self.status = status
        self.seq_ok = seq_ok
        self.sent: list[dict] = []
        self.headers: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.headers.append(dict(request.headers))
        if not self.seq_ok and "sequence_id" in body:
            return httpx.Response(400, json={"error": "invalid request: unknown field sequence_id"})
        self.sent.append(body)
        return httpx.Response(self.status, json={"id": "x"})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


async def _db():
    agen = app.dependency_overrides[get_db]()
    return agen, await agen.__anext__()


async def _services() -> tuple[int, int]:
    agen, db = await _db()
    db.add(Page(name="p", groups=[Group(name="g", services=[Service(name="NAS"), Service(name="Plex")])]))
    await db.commit()
    ids = {s.name: s.id for s in (await db.execute(select(Service))).scalars()}
    await agen.aclose()
    return ids["NAS"], ids["Plex"]


async def _enable(authed, **extra) -> dict:
    body = {"aan": True, "url": "https://ntfy.example", "topic": "homelab_123", "token": "tk_geheim", "uur": 8,
            **extra}
    r = await authed.put("/api/ntfy", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def _run(fake: FakeNtfy, now: datetime | None = None) -> None:
    agen, db = await _db()
    async with fake.client() as client:
        await ntfy.run_ntfy(db, client, now)
    await agen.aclose()


async def _notify(**kw) -> None:
    agen, db = await _db()
    notify(db, **kw)
    await db.commit()
    await agen.aclose()


async def _notify_at(at: datetime, **kw) -> None:
    """Een melding alsof ze op dit moment kwam (de worker stuurt geen meldingen die al 12 uur oud zijn)."""
    agen, db = await _db()
    notify(db, **kw)
    await db.flush()
    n = (await db.execute(select(Notification).order_by(Notification.id.desc()).limit(1))).scalar_one()
    n.ts = at
    await db.commit()
    await agen.aclose()


async def _state() -> dict:
    agen, db = await _db()
    st = await db.get(AppState, ntfy.STATE_KEY)
    await agen.aclose()
    return st.value


def _at(hour: int, day: int = 0) -> datetime:
    local = datetime.now(TZ).replace(hour=hour, minute=5, second=0, microsecond=0) + timedelta(days=day)
    return local.astimezone(timezone.utc)


async def test_settings_hide_token_and_validate(authed):
    r = await authed.get("/api/ntfy")
    assert r.json()["aan"] is False and r.json()["token"] is False
    # Geen server vast in de code (13/12): in het venster of NTFY_URL van ClusterForge. Topic homepage.
    assert r.json()["url"] == "" and r.json()["topic"] == "homepage"
    assert r.json()["bron"] == "eigen" and r.json()["oude_server"] is False
    out = await _enable(authed)
    assert out["token"] is True and "tk_geheim" not in json.dumps(out)
    assert decrypt((await _state())["token"]) == "tk_geheim"
    # Zonder token-veld blijft het token; leeg wist het.
    r = await authed.put("/api/ntfy", json={"aan": True, "url": "https://ntfy.example", "topic": "homelab_123"})
    assert r.json()["token"] is True
    r = await authed.put("/api/ntfy", json={"aan": True, "url": "https://ntfy.example", "topic": "homelab_123",
                                            "token": ""})
    assert r.json()["token"] is False
    for bad in ({"topic": "met spatie"}, {"url": "ftp://x"}, {"topic": ""}):
        r = await authed.put("/api/ntfy", json={"aan": True, "url": "https://ntfy.example", "topic": "t", **bad})
        assert r.status_code == 422, bad


async def test_infra_niet_eigen_wel(authed):
    """Een dienst plat (ook een kritieke) is infra: dat meldt ClusterForge. Een nieuwe open poort wel, met probleem-ID,
    prioriteit 3 en "Opgelost" met dezelfde ID (prioriteit 2)."""
    nas, _ = await _services()
    agen, db = await _db()
    svc = await db.get(Service, nas)
    svc.config = {"kritiek": True}
    await db.commit()
    await agen.aclose()
    await _enable(authed)
    fake = FakeNtfy()
    t = datetime.now(timezone.utc)
    await _run(fake, t)  # oude meldingen (2FA ingeschakeld) worden niet verstuurd
    assert fake.sent == []
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key=f"svc{nas}")
    await _notify(title="Schijf van de homepage is 95% vol", level="err", source="homepage")
    await _notify(title="Back-up mislukt", level="err", source="backup")
    await _notify(title="WAN: nieuwe open poort 8080", body="Shodan ziet 8080.", level="warn", source="beveiliging",
                  key="wan:poort:8080")
    await _run(fake, t)
    assert [m["title"] for m in fake.sent] == ["Homepage: WAN: nieuwe open poort 8080"]
    m = fake.sent[0]
    assert m["priority"] == 3 and m["topic"] == "homelab_123" and "homepage" in m["tags"]
    assert m["sequence_id"] == "homepage-wan-poort-8080" and m["message"].endswith("Probleem-ID: wan:poort:8080")
    assert fake.headers[0]["authorization"] == "Bearer tk_geheim"
    await _notify(title="WAN: poort 8080 is weer dicht", level="ok", source="beveiliging", key="wan:poort:8080",
                  recovers="warn")
    await _run(fake, t)
    m = fake.sent[-1]
    assert m["title"] == "Homepage: Opgelost: WAN: poort 8080 is weer dicht" and m["priority"] == 2
    assert m["sequence_id"] == "homepage-wan-poort-8080"
    out = (await authed.get("/api/ntfy")).json()
    assert out["open"] == [] and {b["bron"] for b in out["bronnen"]} >= {"beveiliging", "tokens"}
    assert "diensten" not in out
    # Opgelost van iets dat nooit via ntfy kwam: niets.
    await _notify(title="NAS weer bereikbaar", level="ok", source="monitor", service_id=nas, key=f"svc{nas}",
                  recovers="err")
    await _notify(title="Opgelost zonder probleem", level="ok", source="beveiliging", key="x", recovers="err")
    await _run(fake, t)
    assert len(fake.sent) == 2


async def test_prioriteitentabel(authed):
    await _enable(authed, min_prio=2)
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="IP op dreigingslijst", level="err", source="beveiliging", key="dreiging:x")
    await _notify(title="Token verloopt", level="warn", source="tokens", key="token:1:a")
    await _notify(title="Info", level="info", source="beveiliging", key="i")
    await _run(fake)
    assert [m["priority"] for m in fake.sent] == [4, 3, 2]
    # Nooit 5: dat is voor een dienst die plat ligt, en dat meldt ClusterForge.
    assert max(ntfy.PRIO.values()) == 4


async def test_dagoverzicht_standaard_uit(authed):
    out = await _enable(authed)
    assert out["dagoverzicht"] is False and out["volgende"] is None
    fake = FakeNtfy()
    await _run(fake, _at(7, day=1))
    await _notify_at(_at(7, day=1), title="CVE-radar: iets", level="warn", source="beveiliging",
                     key="cveradar:CVE-1")
    await _run(fake, _at(7, day=1) + timedelta(minutes=1))
    await _run(fake, _at(9, day=1))
    assert [m["title"] for m in fake.sent] == ["Homepage: CVE-radar: iets"]


async def test_dagoverzicht_alleen_eigen(authed):
    await _enable(authed, dagoverzicht=True, rustig=True)
    fake = FakeNtfy()
    await _run(fake, _at(7, day=1))
    await _notify_at(_at(7, day=1), title="NAS down", level="err", source="monitor", key="svc1")
    await _notify_at(_at(7, day=1), title="Certificaat van onbekende uitgever", level="err", source="beveiliging",
                     key="certdomein:a:1")
    await _run(fake, _at(7, day=1) + timedelta(minutes=1))
    fake.sent.clear()
    await _run(fake, _at(8, day=1))
    assert len(fake.sent) == 1
    msg = fake.sent[0]
    assert msg["title"] == "Homepage: dagoverzicht" and msg["priority"] == 2
    assert "Certificaat van onbekende uitgever" in msg["message"] and "NAS down" not in msg["message"]
    # Dezelfde dag niet nog eens; de volgende dag een rustige dag (prioriteit 1, want rustig staat aan).
    await _run(fake, _at(11, day=1))
    assert len(fake.sent) == 1
    await _run(fake, _at(8, day=2))
    assert fake.sent[-1]["title"] == "Homepage: rustige dag" and fake.sent[-1]["priority"] == 1


async def test_failure_retries_without_losing(authed):
    await _enable(authed)
    down = FakeNtfy(status=503)
    t = datetime.now(timezone.utc)
    await _run(down, t)
    await _notify(title="WAN: nieuwe CVE", level="warn", source="beveiliging", key="wan:cve:1")
    await _run(down, t)
    assert len(down.sent) == 1
    st = await _state()
    assert "503" in st["laatste_fout"] and st["meteen_opnieuw"] and "tk_geheim" not in json.dumps(st)
    await _run(down, t + timedelta(seconds=5))  # wacht nog
    assert len(down.sent) == 1
    up = FakeNtfy()
    await _run(up, t + timedelta(seconds=60))
    assert [m["title"] for m in up.sent] == ["Homepage: WAN: nieuwe CVE"]
    assert (await _state())["laatste_fout"] is None


async def test_oude_ntfy_zonder_sequence_id(authed):
    await _enable(authed)
    old = FakeNtfy(seq_ok=False)
    await _run(old)
    await _notify(title="WAN: nieuwe CVE", level="warn", source="beveiliging", key="wan:cve:1")
    await _run(old)
    assert len(old.sent) == 1 and "sequence_id" not in old.sent[0]
    assert "Probleem-ID: wan:cve:1" in old.sent[0]["message"]


async def test_flood_is_capped(authed):
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    for i in range(9):
        await _notify(title=f"WAN: nieuwe open poort {i}", level="warn", source="beveiliging", key=f"wan:poort:{i}")
    await _run(fake)
    assert len(fake.sent) == ntfy.MEETEN_MAX
    assert fake.sent[-1]["title"] == f"Homepage: {9 - (ntfy.MEETEN_MAX - 1)} meldingen meer"
    assert "wan:poort:0" in fake.sent[-1]["message"]


async def test_aanmeldingen_alleen_met_vink(authed):
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="Check gepauzeerd", level="warn", source="auth")
    await _run(fake)
    assert [m["title"] for m in fake.sent] == ["Homepage: Check gepauzeerd"]
    assert fake.sent[0]["sequence_id"].startswith("homepage-auth-")
    await _enable(authed, beveiliging=False)
    await _notify(title="Iets stilgelegd", level="warn", source="auth")
    await _run(fake)
    assert len(fake.sent) == 1


async def test_test_button(authed, monkeypatch):
    await _enable(authed)
    fake = FakeNtfy()
    monkeypatch.setattr(ntfy_router, "make_client", fake.client)
    r = await authed.post("/api/ntfy/test")
    assert r.status_code == 200 and fake.sent[0]["title"] == "Homepage: testmelding"
    # Zonder eigen link: het adres waarop je het dashboard opende.
    assert fake.sent[0]["click"] == "http://test/?open=notifications"
    r = await authed.post("/api/ntfy/voorbeeld")
    assert r.status_code == 200 and "(voorbeeld)" in fake.sent[1]["title"]
    bad = FakeNtfy(status=403)
    monkeypatch.setattr(ntfy_router, "make_client", bad.client)
    r = await authed.post("/api/ntfy/test")
    assert r.status_code == 502 and "token" in r.json()["detail"]


def test_digest_text():
    t0 = datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc)
    rows = [Notification(id=1, ts=t0, level="err", title="IP op lijst", source="beveiliging", push_key="a"),
            Notification(id=2, ts=t0, level="err", title="IP op lijst", source="beveiliging", push_key="a"),
            Notification(id=3, ts=t0 + timedelta(minutes=20), level="ok", title="IP niet meer op lijst",
                         source="beveiliging", push_key="a", recovers="err"),
            Notification(id=4, ts=t0, level="info", title="Info over sleutel", source="beveiliging", push_key="i"),
            Notification(id=5, ts=t0, level="warn", title="Token verloopt", source="tokens", push_key="t"),
            Notification(id=6, ts=t0, level="err", title="NAS down", source="monitor", push_key="svc1")]
    title, text, prio, _ = ntfy.digest(rows, "warn", None)
    assert prio == 2
    assert "Info over sleutel" not in text and "NAS down" not in text
    assert "IP op lijst (14:00, 2×), opgelost 14:20" in text
    assert text.splitlines()[0] == "1 waarschuwing nog open, 1 opgelost (de voorbije dag)."
    _, text, _, _ = ntfy.digest(rows, "info", None)
    assert "Info over sleutel" in text


@pytest.mark.parametrize(("token", "expect"), [("tk_abc", "Bearer tk_abc"), ("jonas:pw", "Basic ")])
async def test_auth_header(token, expect):
    from app.security import encrypt
    fake = FakeNtfy()
    async with fake.client() as c:
        err = await ntfy.publish(c, {"url": "https://n.example", "topic": "t", "token": encrypt(token)}, "x", "y")
    assert err is None and fake.headers[0]["authorization"].startswith(expect)


async def test_herhalingen_gebundeld(authed):
    """Hetzelfde open probleem: niet opnieuw (ook niet na een uur), erger wel meteen, na 24 uur één herinnering met het
    aantal keer, en Opgelost sluit het; daarna is het weer nieuw."""
    await _enable(authed)
    fake = FakeNtfy()
    t = datetime.now(timezone.utc)
    await _run(fake, t)
    k = "sleutels:quotum:abuseipdb"
    steps = [(timedelta(minutes=0), "Quotum bijna op", "warn"), (timedelta(minutes=30), "Quotum bijna op", "warn"),
             (timedelta(minutes=90), "Quotum bijna op", "warn"), (timedelta(minutes=100), "Sleutel geweigerd", "err"),
             (timedelta(hours=26), "Sleutel geweigerd", "err"), (timedelta(hours=27), "Weer in orde", "ok"),
             (timedelta(hours=28), "Quotum bijna op", "warn")]
    for delta, title, level in steps:
        await _notify_at(t + delta, title=title, level=level, source="beveiliging", key=k,
                         recovers="err" if level == "ok" else None)
        await _run(fake, t + delta)
    assert [m["title"] for m in fake.sent] == [
        "Homepage: Quotum bijna op", "Homepage: Sleutel geweigerd", "Homepage: Sleutel geweigerd (nog open)",
        "Homepage: Opgelost: Weer in orde", "Homepage: Quotum bijna op"]
    assert "5× gezien sinds" in fake.sent[2]["message"]
    assert {m["sequence_id"] for m in fake.sent} == {"homepage-sleutels-quotum-abuseipdb"}
    out = (await authed.get("/api/ntfy")).json()
    assert [p["id"] for p in out["open"]] == [k]


async def test_minimale_prioriteit(authed):
    out = await _enable(authed, min_prio=4)
    assert out["min_prio"] == 4
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="Nieuwe poort", level="warn", source="beveiliging", key="a")
    await _notify(title="IP op lijst", level="err", source="beveiliging", key="b")
    await _run(fake)
    await _notify(title="Poort dicht", level="ok", source="beveiliging", key="a", recovers="warn")
    await _notify(title="IP van lijst", level="ok", source="beveiliging", key="b", recovers="err")
    await _run(fake)
    # Oranje gaat niet naar ntfy (en zijn Opgelost ook niet); het Opgelost van wat verstuurd werd wel.
    assert [m["title"] for m in fake.sent] == ["Homepage: IP op lijst", "Homepage: Opgelost: IP van lijst"]
    for bad in (1, 5):
        assert (await authed.put("/api/ntfy", json={"aan": True, "url": "https://ntfy.example", "topic": "t",
                                                     "min_prio": bad})).status_code == 422
    # Een oude instelling 5 (van vóór de tabel) telt als 4.
    assert ntfy.settings({"min_prio": 5})["min_prio"] == 4


async def test_clusterforge_omgeving(authed, monkeypatch):
    """ClusterForge zet NTFY_URL/NTFY_TOKEN/NTFY_TOPIC: die gaan voor, het token komt nooit in de database of terug."""
    monkeypatch.setenv("NTFY_TOKEN", "tk_vancf")
    monkeypatch.setenv("NTFY_URL", "http://192.168.61.10/")
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    out = (await authed.get("/api/ntfy")).json()
    assert out["bron"] == "clusterforge" and out["aan"] is True and out["token"] is True
    assert out["url"] == "http://192.168.61.10" and out["topic"] == "homepage" and "tk_vancf" not in json.dumps(out)
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="IP op lijst", level="err", source="beveiliging", key="a")
    await _run(fake)
    assert [m["topic"] for m in fake.sent] == ["homepage"]
    assert fake.headers[0]["authorization"] == "Bearer tk_vancf"
    # Server en topic uit het venster tellen niet; uitzetten wel.
    r = await authed.put("/api/ntfy", json={"aan": False, "url": "https://elders.example", "topic": "x"})
    assert r.status_code == 200 and r.json()["aan"] is False and r.json()["url"] == "http://192.168.61.10"
    st = await _state()
    assert "tk_vancf" not in json.dumps(st)
    await _notify(title="IP op andere lijst", level="err", source="beveiliging", key="c")
    await _run(fake)
    assert len(fake.sent) == 1
    monkeypatch.setenv("NTFY_TOKEN", "")
    assert (await authed.get("/api/ntfy")).json()["bron"] == "eigen"


async def test_plugin_uit(authed):
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    assert (await authed.put("/api/plugins/ntfy", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/ntfy")).status_code == 404
    await _notify(title="IP op lijst", level="err", source="beveiliging", key="a")
    await _run(fake)
    assert fake.sent == []


def test_sequence_id():
    assert ntfy.sequence_id("wan:poort:443") == "homepage-wan-poort-443"
    long = ntfy.sequence_id("certdomein:" + "x" * 100)
    assert len(long) <= 64 and ntfy.SEQ_RE.search(long) is None
