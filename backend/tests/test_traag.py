"""Ronde 9 nr. 4: een check trager dan de drempel krijgt het label "traag", zonder down te gaan."""

import pytest

from app.monitoring import checks
from app.monitoring.checks import SELF_SIGNED, Outcome, run_check, slow_note
from app.schemas import clean_check


def test_drempel():
    assert slow_note({"slow_ms": 500}, Outcome(True, 812.4)).note == "traag: 812 ms"
    assert slow_note({"slow_ms": 500}, Outcome(True, 120.0)).note is None
    assert slow_note({}, Outcome(True, 9999.0)).note is None
    # Down blijft down, zonder label; een bestaande kanttekening blijft staan.
    assert slow_note({"slow_ms": 500}, Outcome(False, 900.0, error="x")).note is None
    assert slow_note({"slow_ms": 500}, Outcome(True, 900.0, note=SELF_SIGNED)).note == f"{SELF_SIGNED}, traag: 900 ms"
    assert slow_note({"slow_ms": "kapot"}, Outcome(True, 900.0)).note is None


async def test_via_run_check(monkeypatch):
    async def tcp(target, timeout=5, check=None):
        return Outcome(True, 700.0)
    monkeypatch.setattr(checks, "check_tcp", tcp)
    out = await run_check({"type": "tcp", "target": "192.0.2.1:22", "slow_ms": 250}, None)
    assert out.ok and out.note == "traag: 700 ms"


def test_instelling():
    assert clean_check({"type": "http", "slow_ms": 500})["slow_ms"] == 500
    assert "slow_ms" not in clean_check({"type": "push", "slow_ms": 500})
    with pytest.raises(ValueError, match="slow_ms"):
        clean_check({"type": "http", "slow_ms": 0})
