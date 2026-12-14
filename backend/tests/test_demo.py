"""De demodata (python -m app.demo): verzonnen tegels met een week aan checks, zonder echte adressen."""
import re
from contextlib import asynccontextmanager

import pytest

from app import demo
from app.db import get_db
from app.main import app


@asynccontextmanager
async def _maker():
    gen = app.dependency_overrides[get_db]()
    db = await gen.__anext__()
    try:
        yield db
    finally:
        await gen.aclose()


async def test_demo_vult_het_dashboard(authed):
    out = await demo.seed(days=1, step_min=30, maker=_maker)
    assert out["services"] == sum(len(items) for _, groups in demo.DEMO for _, items in groups)
    status = (await authed.get("/api/status")).json()
    states = [v["status"] for v in status.values() if isinstance(v, dict) and "status" in v]
    assert states.count("down") == 1 and states.count("up") == out["services"] - 1
    layout = (await authed.get("/api/layout")).json()
    assert "Jellyfin" in str(layout)
    # Voor de screenshots (Jonas 14/12): schijven, tijdlijn en CVE-radar, allemaal verzonnen.
    radar = (await authed.get("/api/cveradar")).json()
    assert [r["cve"] for r in radar["data"]["rijen"]][0] == "CVE-2099-0001"
    tijdlijn = str((await authed.get("/api/timeline")).json())
    assert "Nightly backup finished" in tijdlijn
    # Een tweede keer weigert hij: er zijn al tegels.
    with pytest.raises(SystemExit):
        await demo.seed(days=1, step_min=30, maker=_maker)


def test_demo_zonder_echte_adressen():
    tekst = str(demo.DEMO) + demo.DOWN_TARGET
    hosts = re.findall(r"https?://([^/:'\"]+)", tekst)
    assert hosts and all(h.endswith(".example.com") or h.startswith("192.0.2.") for h in hosts)


def test_demo_schijven_verzonnen():
    from datetime import datetime, timezone

    class Db:
        added: list = []

        def add(self, x):
            self.added.append(x)

        def add_all(self, xs):
            self.added.extend(xs)

    db = Db()
    demo._extras(db, datetime.now(timezone.utc), {})
    hosts = next(x.value for x in db.added if getattr(x, "key", None) == "health")["hosts"]
    assert {h["host"] for h in hosts} <= {"192.0.2.21", "192.0.2.22"}
    levels = [d["level"] for h in hosts for d in h["disks"]]
    assert "warn" in levels and "ok" in levels
