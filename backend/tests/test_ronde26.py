"""Ronde 26: nachtrust voor ntfy en Web Push, certificaatdrempel per check, toegankelijkheid."""
from datetime import datetime, timezone

from app.monitoring import ntfy
from app.monitoring.push import TZ

from .test_ntfy import FakeNtfy, _enable, _notify, _run, _services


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
    nas, plex = await _services()
    for s in (nas, plex):
        await authed.put("/api/ntfy/kritiek", json={"service_id": s, "kritiek": True})
    hour = datetime.now(TZ).hour
    cfg = await _enable(authed, nacht_van=hour, nacht_tot=(hour + 2) % 24)
    assert (cfg["nacht_van"], cfg["nacht_tot"]) == (hour, (hour + 2) % 24)
    fake = FakeNtfy()
    now = datetime.now(timezone.utc)
    await _run(fake, now)
    await _notify(title="NAS down", level="err", source="monitor", service_id=nas, key=f"svc{nas}")
    await _notify(title="Plex traag", level="warn", source="monitor", service_id=plex, key=f"svc{plex}")
    await _notify(title="Plex weer gewoon", level="ok", source="monitor", service_id=plex, key=f"svc{plex}",
                  recovers="warn")
    await _run(fake, now)
    assert [m["title"] for m in fake.sent] == ["NAS down"]
    # Zonder nachtrust komt oranje wel meteen.
    await _enable(authed)
    await _notify(title="Plex weer traag", level="warn", source="monitor", service_id=plex, key=f"svc{plex}b")
    await _run(fake, now)
    assert fake.sent[-1]["title"] == "Plex weer traag"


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
