"""ntfy: instellingen, kritieke diensten meteen, de dagelijkse samenvatting, en wat er gebeurt als ntfy faalt."""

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
    def __init__(self, status: int = 200):
        self.status = status
        self.sent: list[dict] = []
        self.headers: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        self.headers.append(dict(request.headers))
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
    # 8/12: de centrale ntfy van ClusterForge (cluster Mailrelay), topic homepage.
    assert r.json()["url"] == "http://192.168.109.10" and r.json()["topic"] == "homepage"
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


async def test_mark_critical(authed):
    nas, plex = await _services()
    r = await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    assert r.status_code == 200
    out = (await authed.get("/api/ntfy")).json()
    assert {d["naam"]: d["kritiek"] for d in out["diensten"]} == {"NAS": True, "Plex": False}
    r = await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": False})
    out = (await authed.get("/api/ntfy")).json()
    assert not any(d["kritiek"] for d in out["diensten"])


async def test_critical_now_rest_in_digest(authed):
    nas, plex = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    await _enable(authed)
    fake = FakeNtfy()
    morning = datetime.now(timezone.utc)  # vóór of na 8 uur: vandaag komt er geen samenvatting meer
    await _run(fake, morning)  # oude meldingen (2FA ingeschakeld) worden niet verstuurd
    assert fake.sent == []
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key=f"svc{nas}")
    await _notify(title="Plex down", level="err", source="monitor", service_id=plex, key=f"svc{plex}")
    await _run(fake, morning)
    assert [m["title"] for m in fake.sent] == ["Homepage: NAS down"]
    assert fake.sent[0]["priority"] == 5 and "homepage" in fake.sent[0]["tags"] and fake.sent[0]["topic"] == "homelab_123"
    assert fake.headers[0]["authorization"] == "Bearer tk_geheim"
    await _notify(title="NAS weer bereikbaar", level="ok", source="monitor", service_id=nas, key=f"svc{nas}",
                  recovers="err")
    await _run(fake, morning)
    assert fake.sent[-1]["title"] == "Homepage: NAS weer bereikbaar" and fake.sent[-1]["priority"] == 3
    # De volgende ochtend om 8 uur: één samenvatting met alles, ook de kritieke.
    fake.sent.clear()
    await _run(fake, _at(8, day=1))
    assert len(fake.sent) == 1
    msg = fake.sent[0]
    assert msg["title"] == "Homepage: dagoverzicht" and msg["priority"] == 4
    assert "Plex down" in msg["message"] and "★ NAS down" in msg["message"] and "hersteld" in msg["message"]
    assert msg["message"].startswith("1 storing nog open, 1 opgelost")
    # Dezelfde dag niet nog eens.
    await _run(fake, _at(8, day=1) + timedelta(hours=3))
    assert len(fake.sent) == 1


async def test_quiet_day(authed):
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake, _at(7, day=1))
    await _run(fake, _at(8, day=1))
    assert fake.sent == []
    assert (await _state())["laatste_dag"] == _at(8, day=1).astimezone(TZ).date().isoformat()
    await _enable(authed, rustig=True)  # al aan: cursors blijven
    await _run(fake, _at(8, day=2))
    assert [m["title"] for m in fake.sent] == ["Homepage: rustige dag"]


async def test_failure_retries_without_losing(authed):
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    await _enable(authed)
    down = FakeNtfy(status=503)
    t = datetime.now(timezone.utc)
    await _run(down, t)
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key=f"svc{nas}")
    await _run(down, t)
    assert len(down.sent) == 1
    st = await _state()
    assert "503" in st["laatste_fout"] and st["meteen_opnieuw"]
    await _run(down, t + timedelta(seconds=5))  # wacht nog
    assert len(down.sent) == 1
    up = FakeNtfy()
    await _run(up, t + timedelta(seconds=60))
    assert [m["title"] for m in up.sent] == ["Homepage: NAS down"]
    assert (await _state())["laatste_fout"] is None


async def test_flood_is_capped(authed):
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    for i in range(9):
        await _notify(title=f"NAS probleem {i}", level="warn", source="monitor", service_id=nas)
    await _run(fake)
    assert len(fake.sent) == ntfy.MEETEN_MAX
    assert fake.sent[-1]["title"] == f"Homepage: {9 - (ntfy.MEETEN_MAX - 1)} kritieke meldingen meer"


async def test_security_now(authed):
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="Check gepauzeerd", level="warn", source="auth")
    await _run(fake)
    assert [m["title"] for m in fake.sent] == ["Homepage: Check gepauzeerd"]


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
    rows = [Notification(id=1, ts=t0, level="err", title="NAS down", source="monitor", push_key="a"),
            Notification(id=2, ts=t0, level="err", title="NAS down", source="monitor", push_key="a"),
            Notification(id=3, ts=t0 + timedelta(minutes=20), level="ok", title="NAS weer bereikbaar",
                         source="monitor", push_key="a", recovers="err"),
            Notification(id=4, ts=t0, level="info", title="Back-up gelukt", source="pbs"),
            Notification(id=5, ts=t0, level="warn", title="Schijf 85%", source="hardware")]
    title, text, prio, _ = ntfy.digest(rows, "warn", None)
    assert prio == 3
    assert "Back-up gelukt" not in text
    assert "NAS down (14:00, 2×), hersteld 14:20" in text
    assert text.splitlines()[0] == "1 waarschuwing nog open, 1 opgelost (de voorbije dag)."
    _, text, _, _ = ntfy.digest(rows, "info", None)
    assert "Back-up gelukt" in text


@pytest.mark.parametrize(("token", "expect"), [("tk_abc", "Bearer tk_abc"), ("jonas:pw", "Basic ")])
async def test_auth_header(token, expect):
    from app.security import encrypt
    fake = FakeNtfy()
    async with fake.client() as c:
        err = await ntfy.publish(c, {"url": "https://n.example", "topic": "t", "token": encrypt(token)}, "x", "y")
    assert err is None and fake.headers[0]["authorization"].startswith(expect)


async def test_dubbel_hoogstens_een_keer_per_uur(authed):
    """Handleiding ntfy (8/12): hetzelfde probleem hoogstens 1x per uur, erger wel meteen, en opgelost als het verstuurd werd."""
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    await _enable(authed)
    fake = FakeNtfy()
    t = datetime.now(timezone.utc)
    await _run(fake, t)
    k = f"svc{nas}"
    await _notify(title="NAS traag", level="warn", source="monitor", service_id=nas, key=k)
    await _run(fake, t)
    await _notify(title="NAS weer ok", level="ok", source="monitor", service_id=nas, key=k, recovers="warn")
    await _run(fake, t + timedelta(minutes=1))
    # Flappert: binnen het uur opnieuw traag (niet), en dat herstel ook niet.
    await _notify(title="NAS traag", level="warn", source="monitor", service_id=nas, key=k)
    await _run(fake, t + timedelta(minutes=10))
    await _notify(title="NAS weer ok", level="ok", source="monitor", service_id=nas, key=k, recovers="warn")
    await _run(fake, t + timedelta(minutes=11))
    # Erger (rood) wel meteen; na een uur ook oranje weer.
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key=k)
    await _run(fake, t + timedelta(minutes=20))
    await _notify(title="NAS weer ok", level="ok", source="monitor", service_id=nas, key=k, recovers="err")
    await _run(fake, t + timedelta(minutes=21))
    await _notify(title="NAS traag", level="warn", source="monitor", service_id=nas, key=k)
    await _run(fake, t + timedelta(minutes=90))
    # (Zonder de dagelijkse samenvatting, die afhangt van het uur waarop de test draait.)
    assert [m["title"] for m in fake.sent if m["title"] != "Homepage: dagoverzicht"] == [
        "Homepage: NAS traag", "Homepage: NAS weer ok", "Homepage: NAS down",
        "Homepage: NAS weer ok", "Homepage: NAS traag"]


async def test_minimale_prioriteit(authed):
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    out = await _enable(authed, min_prio=5)
    assert out["min_prio"] == 5
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="NAS traag", level="warn", source="monitor", service_id=nas, key="a")
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key="b")
    await _run(fake)
    await _notify(title="NAS weer ok", level="ok", source="monitor", service_id=nas, key="a", recovers="warn")
    await _notify(title="NAS weer bereikbaar", level="ok", source="monitor", service_id=nas, key="b", recovers="err")
    await _run(fake)
    # Oranje wacht op de samenvatting (en zijn herstel ook); het herstel van wat verstuurd werd komt wel.
    assert [m["title"] for m in fake.sent] == ["Homepage: NAS down", "Homepage: NAS weer bereikbaar"]
    assert (await authed.put("/api/ntfy", json={"aan": True, "url": "https://ntfy.example", "topic": "t",
                                                 "min_prio": 2})).status_code == 422


async def test_clusterforge_omgeving(authed, monkeypatch):
    """ClusterForge zet NTFY_URL/NTFY_TOKEN/NTFY_TOPIC: die gaan voor, het token komt nooit in de database of terug."""
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    monkeypatch.setenv("NTFY_TOKEN", "tk_vancf")
    monkeypatch.setenv("NTFY_URL", "")
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    out = (await authed.get("/api/ntfy")).json()
    assert out["bron"] == "clusterforge" and out["aan"] is True and out["token"] is True
    assert out["url"] == "http://192.168.109.10" and out["topic"] == "homepage" and "tk_vancf" not in json.dumps(out)
    fake = FakeNtfy()
    await _run(fake)
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key="a")
    await _run(fake)
    assert [m["topic"] for m in fake.sent] == ["homepage"]
    assert fake.headers[0]["authorization"] == "Bearer tk_vancf"
    # Server en topic uit het venster tellen niet; uitzetten wel.
    r = await authed.put("/api/ntfy", json={"aan": False, "url": "https://elders.example", "topic": "x"})
    assert r.status_code == 200 and r.json()["aan"] is False and r.json()["url"] == "http://192.168.109.10"
    st = await _state()
    assert "tk_vancf" not in json.dumps(st)
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key="c")
    await _run(fake)
    assert len(fake.sent) == 1
    monkeypatch.setenv("NTFY_TOKEN", "")
    assert (await authed.get("/api/ntfy")).json()["bron"] == "eigen"


async def test_plugin_uit(authed):
    nas, _ = await _services()
    await authed.put("/api/ntfy/kritiek", json={"service_id": nas, "kritiek": True})
    await _enable(authed)
    fake = FakeNtfy()
    await _run(fake)
    assert (await authed.put("/api/plugins/ntfy", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/ntfy")).status_code == 404
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key="a")
    await _run(fake)
    assert fake.sent == []
