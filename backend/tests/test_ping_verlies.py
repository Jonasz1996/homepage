"""Ronde 10 nr. 1: ping met meer pakketten, het gemiddelde en het pakketverlies."""
import pytest

from app.monitoring import checks
from app.schemas import CheckIn

IPUTILS = """PING 192.168.40.10 (192.168.40.10) 56(84) bytes of data.
64 bytes from 192.168.40.10: icmp_seq=1 ttl=64 time=0.512 ms
64 bytes from 192.168.40.10: icmp_seq=3 ttl=64 time=0.734 ms

--- 192.168.40.10 ping statistics ---
3 packets transmitted, 2 received, 33.3333% packet loss, time 405ms
rtt min/avg/max/mdev = 0.512/0.623/0.734/0.111 ms
"""
BUSYBOX = """PING 10.0.0.1 (10.0.0.1): 56 data bytes
64 bytes from 10.0.0.1: seq=0 ttl=64 time=1.200 ms

--- 10.0.0.1 ping statistics ---
3 packets transmitted, 1 packets received, 66% packet loss
round-trip min/avg/max = 1.200/1.200/1.200 ms
"""
NIETS = """--- 10.0.0.9 ping statistics ---
3 packets transmitted, 0 received, 100% packet loss, time 410ms
"""


def test_gemiddelde_en_verlies_onder_drempel():
    out = checks.ping_result(IPUTILS, 1, {})
    assert out.ok and out.latency_ms == pytest.approx(0.623) and out.note is None


def test_verlies_boven_drempel():
    out = checks.ping_result(IPUTILS, 1, {"loss_pct": 30})
    assert out.ok and out.note == "verlies: 33 %"
    out = checks.ping_result(BUSYBOX, 1, {})
    assert out.ok and out.latency_ms == pytest.approx(1.2) and out.note == "verlies: 67 %"


def test_alles_kwijt_is_down():
    assert checks.ping_result(NIETS, 1, {}) is None


def test_oude_uitvoer_met_een_pakket():
    out = checks.ping_result("64 bytes from x: icmp_seq=1 ttl=64 time=2.5 ms\n", 0)
    assert out.ok and out.latency_ms == 2.5


def test_aantal_begrensd():
    assert checks.ping_count({}) == 3
    assert checks.ping_count({"ping_count": 1}) == 1
    assert checks.ping_count({"ping_count": 50}) == 10
    assert checks.ping_count({"ping_count": "x"}) == 3


def test_schema_alleen_voor_ping():
    c = CheckIn(type="ping", target="10.0.0.1", ping_count=5, loss_pct=20)
    assert (c.ping_count, c.loss_pct) == (5, 20)
    c = CheckIn(type="tcp", target="10.0.0.1:22", ping_count=5, loss_pct=20)
    assert c.ping_count is None and c.loss_pct is None
    with pytest.raises(ValueError, match="ping_count"):
        CheckIn(type="ping", target="10.0.0.1", ping_count=11)


async def test_check_ping_geeft_check_door(monkeypatch):
    seen = {}

    class Proc:
        returncode = 1

        async def communicate(self):
            return IPUTILS.encode(), b""

    async def fake_exec(*args, **kw):
        seen["args"] = args
        return Proc()
    monkeypatch.setattr(checks.asyncio, "create_subprocess_exec", fake_exec)
    out = await checks.run_check({"type": "ping", "target": "192.168.40.10", "ping_count": 4, "loss_pct": 10}, None)
    assert seen["args"][:3] == ("ping", "-c", "4")
    assert out.ok and out.note == "verlies: 33 %"
