"""Plugin CVE-radar (Jonas, 2026-12-08): CISA KEV gefilterd op merken, EPSS erbij, meldingen voor nieuwe lekken."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app import secapi
from app.db import get_db
from app.main import app
from app.models import Notification
from app.routers import cveradar

KEV = {"catalogVersion": "2026.12.08", "dateReleased": "2026-12-08T12:00:00Z", "vulnerabilities": [
    {"cveID": "CVE-2024-6387", "vendorProject": "OpenBSD", "product": "OpenSSH", "vulnerabilityName": "regreSSHion",
     "dateAdded": "2026-12-01", "dueDate": "2026-12-22", "shortDescription": "Race condition", "requiredAction": "Patch",
     "knownRansomwareCampaignUse": "Unknown"},
    {"cveID": "CVE-2025-0001", "vendorProject": "Microsoft", "product": "Exchange", "vulnerabilityName": "x",
     "dateAdded": "2026-12-02"},
    {"cveID": "CVE-2023-0002", "vendorProject": "Proxmox", "product": "Virtual Environment", "vulnerabilityName": "y",
     "dateAdded": "2025-01-10", "knownRansomwareCampaignUse": "Known"}]}
STATE = {"kev": KEV, "epss": "ok", "kev_down": False}
SEEN: list[httpx.Request] = []


def handler(req: httpx.Request) -> httpx.Response:
    SEEN.append(req)
    assert req.method == "GET"
    if req.url.host == "www.cisa.gov":
        if STATE["kev_down"]:
            return httpx.Response(503)
        return httpx.Response(200, json=STATE["kev"])
    if req.url.host == "api.first.org":
        if STATE["epss"] == "down":
            return httpx.Response(500)
        cves = req.url.params["cve"].split(",")
        return httpx.Response(200, json={"data": [{"cve": c, "epss": "0.9731", "percentile": "0.99912"} for c in cves]})
    return httpx.Response(404)


@pytest.fixture
def mock(monkeypatch):
    SEEN.clear()
    STATE.update(kev={**KEV, "vulnerabilities": list(KEV["vulnerabilities"])}, epss="ok", kev_down=False)
    real = httpx.AsyncClient
    monkeypatch.setattr(secapi, "make_client", lambda: real(transport=httpx.MockTransport(handler)))
    cveradar._gap.last.clear()


async def _run(now, force=False):
    agen = app.dependency_overrides[get_db]()
    db = await agen.__anext__()
    await cveradar.run(db, now, force=force)
    await db.commit()
    notes = list((await db.execute(select(Notification).where(Notification.source == "beveiliging"))).scalars())
    await agen.aclose()
    return notes


def test_filter_op_merken():
    rows, total = cveradar.pick(KEV, ["openssh", "Proxmox"])
    assert total == 3 and [r["cve"] for r in rows] == ["CVE-2024-6387", "CVE-2023-0002"]
    assert rows[0]["merk"] == "openssh" and rows[1]["ransomware"] is True


async def test_kev_epss_en_meldingen(authed, mock):
    t = datetime.now(timezone.utc)
    assert await _run(t) == []  # nulmeting
    d = (await authed.get("/api/cveradar")).json()
    rows = d["data"]["rijen"]
    assert [r["cve"] for r in rows] == ["CVE-2024-6387", "CVE-2023-0002"] and "gezien" not in d["data"]
    assert rows[0]["epss"] == 0.9731 and rows[0]["url"] == "https://nvd.nist.gov/vuln/detail/CVE-2024-6387"
    assert d["data"]["totaal"] == 3 and d["data"]["catalogus"] == "2026.12.08"
    # Nog vers: niet opnieuw.
    n = len(SEEN)
    await _run(t + timedelta(hours=2))
    assert len(SEEN) == n
    # Twaalf uur later: een nieuw lek voor Debian.
    STATE["kev"]["vulnerabilities"].append({"cveID": "CVE-2026-1111", "vendorProject": "Debian", "product": "glibc",
                                            "vulnerabilityName": "z", "dateAdded": "2026-12-08"})
    notes = await _run(t + timedelta(hours=13))
    assert len(notes) == 1 and notes[0].title == "CVE-radar: CVE-2026-1111 in Debian glibc actief misbruikt"
    assert notes[0].level == "warn" and notes[0].push_key.startswith("cveradar:CVE-")
    d = (await authed.get("/api/cveradar")).json()
    assert d["data"]["nieuw"] == ["CVE-2026-1111"]
    # Niet nog eens bij de volgende ronde.
    assert len(await _run(t + timedelta(hours=26))) == 1
    # CISA plat: laatste lijst blijft, verouderd.
    STATE["kev_down"] = True
    await _run(t + timedelta(hours=39))
    d = (await authed.get("/api/cveradar")).json()
    assert d["verouderd"] and d["fout"] == "antwoord 503" and len(d["data"]["rijen"]) == 3


async def test_epss_plat_en_andere_merken(authed, mock):
    STATE["epss"] = "down"
    d = (await authed.post("/api/cveradar/vernieuwen")).json()
    assert d["data"]["epss_fout"] == "antwoord 500" and "epss" not in d["data"]["rijen"][0] and not d["verouderd"]
    assert (await authed.put("/api/cveradar/settings", json={"merken": [" "]})).status_code == 422
    # Een merk erbij: geen vloed aan meldingen voor wat er al in de catalogus stond.
    r = await authed.put("/api/cveradar/settings", json={"merken": ["OpenSSH", "Microsoft"]})
    assert r.json()["instellingen"]["merken"] == ["OpenSSH", "Microsoft"]
    notes = await _run(datetime.now(timezone.utc))
    assert notes == []
    d = (await authed.get("/api/cveradar")).json()
    assert {r["cve"] for r in d["data"]["rijen"]} == {"CVE-2024-6387", "CVE-2025-0001"}
    w = (await authed.get("/api/widgetrij")).json()["items"]
    row = next(r for r in next(x for x in w if x["key"] == "beveiliging")["rows"] if r["w"] == "cveradar")
    assert row["t"] == "CVE-radar"


async def test_plugin_uit(authed, mock):
    assert (await authed.put("/api/plugins/cveradar", json={"aan": False})).status_code == 200
    assert (await authed.get("/api/cveradar")).status_code == 404
    await _run(datetime.now(timezone.utc), force=True)
    assert SEEN == []
