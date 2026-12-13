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
    # Een tweede keer weigert hij: er zijn al tegels.
    with pytest.raises(SystemExit):
        await demo.seed(days=1, step_min=30, maker=_maker)


def test_demo_zonder_echte_adressen():
    tekst = str(demo.DEMO) + demo.DOWN_TARGET
    hosts = re.findall(r"https?://([^/:'\"]+)", tekst)
    assert hosts and all(h.endswith(".example.com") or h.startswith("192.0.2.") for h in hosts)
