"""BACKLOG J2: tegels met live info. De laatste back-up op elke tegel van een CT/VM, en downloadclients."""

from types import SimpleNamespace

from app.integrations import calls
from app.integrations.templates import TEMPLATES, match
from app.models import AppState
from app.monitoring import coverage

from .test_capacity import _db
from .test_overzicht import _group, _svc

COV = {"at": "2026-11-30T12:00:00+00:00", "clusters": [{"rows": [
    {"vmid": 105, "name": "plex", "type": "ct", "newest": 3600.0, "level": "ok", "why": "2 kopieën", "pbs_count": 2},
    {"vmid": 110, "name": "readarr", "type": "ct", "newest": None, "level": "err", "why": "zit in geen enkele back-upjob"},
    {"vmid": 120, "name": "docker", "type": "vm", "newest": 7200.0, "level": "warn", "why": "maar één kopie"},
    {"vmid": 121, "name": "docker", "type": "vm", "newest": 60.0, "level": "ok", "why": "2 kopieën"},
]}]}


def test_per_tegel_op_naam():
    got = coverage.per_service(COV, [
        (1, "Plex", "https://plex.example.com", {}),            # op naam
        (2, "Boeken", "https://readarr.example.com", None),     # op de eerste naam van het adres
        (3, "Docker", "http://192.168.40.9", {}),                # twee VM's heten docker: geen gok
        (4, "Iets", "http://192.168.40.10", {"vmid": "121"}),    # de tegel zegt het zelf
        (5, "Onbekend", "https://x.example.com", {}),
    ])
    assert got[1]["vmid"] == 105 and got[1]["age"] == 3600.0 and got[1]["at"] == COV["at"]
    assert got[2]["vmid"] == 110 and got[2]["age"] is None and got[2]["level"] == "err"
    assert 3 not in got and 5 not in got
    assert got[4]["vmid"] == 121
    assert coverage.per_service(None, [(1, "Plex", None, None)]) == {}


async def test_status_geeft_de_back_up_mee(authed):
    g = await _group(authed)
    sid = await _svc(authed, g, "", "https://plex.example.com", name="Plex")
    agen, db = await _db()
    db.add(AppState(key=coverage.STATE_KEY, value=COV))
    await db.commit()
    await agen.aclose()
    st = (await authed.get("/api/status")).json()
    assert st[str(sid)]["backup"]["vmid"] == 105


def test_downloadclients():
    for key in ("qbittorrent", "nzbget", "pyload"):
        assert key in TEMPLATES and TEMPLATES[key]["category"] == "Downloads"
    assert match(SimpleNamespace(name="qBittorrent", icon=None, url="https://qbittorrent.example.com")) == "qbittorrent"
    assert match(SimpleNamespace(name="Pyload", icon=None, url=None)) == "pyload"
    tile = next(c for c in TEMPLATES["qbittorrent"]["calls"] if c["name"] == "overdracht")
    vals = [calls.value({"dl_info_speed": 2048000, "up_info_speed": 0}, f)[0] for f in tile["fields"]]
    assert vals == [{"bytes": 2048000}, {"bytes": 0}]
    nz = next(c for c in TEMPLATES["nzbget"]["calls"] if c["name"] == "wachtrij")
    assert calls.value({"result": [{"NZBID": 1}, {"NZBID": 2}, {"NZBID": 3}]}, nz["fields"][0])[0] == 3
