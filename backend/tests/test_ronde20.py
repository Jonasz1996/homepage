"""Ronde 20: de rest van een HTTP-monitor van Uptime Kuma."""
import pytest

from app.monitoring.checks import _lookup, path_parts
from app.routers.importexport import kuma_check
from app.schemas import clean_check

DATA = {"data": {"status": "ok", "items": [{"naam": "a"}, {"naam": "b"}], "a b": 1}}


@pytest.mark.parametrize(("path", "want"), [
    ("data.status", ["data", "status"]),
    ("$.data.status", ["data", "status"]),
    ("$data.status", ["data", "status"]),
    ("data.items[1].naam", ["data", "items", "1", "naam"]),
    ("$['data'][\"a b\"]", ["data", "a b"]),
    ("$", []),
])
def test_path_parts(path, want):
    """Nr. 1: het pad zoals Kuma en Gatus het schrijven."""
    assert path_parts(path) == want


def test_lookup_met_haakjes():
    assert _lookup(DATA, "$.data.items[1].naam") == "b"
    assert _lookup(DATA, "data.items.0.naam") == "a"
    assert _lookup(DATA, "$.data['a b']") == 1
    assert _lookup(DATA, "$.data.items[5].naam") is None


def _kuma(**velden):
    return kuma_check({"type": "json-query", "url": "https://app.example/api", **velden})


def test_kuma_json_query():
    """Nr. 1: pad en verwachte waarde komen mee; een andere operator dan == alleen het pad; JSONata-functies niet."""
    c = clean_check(_kuma(jsonPath="$.status", expectedValue="ok"))
    assert (c["type"], c["json_path"], c["json_value"]) == ("http", "$.status", "ok")
    c = clean_check(_kuma(jsonPath="data.up", expectedValue=True))
    assert c["json_value"] == "true"
    c = clean_check(_kuma(jsonPath="$.count", jsonPathOperator=">", expectedValue="3"))
    assert c["json_path"] == "$.count" and "json_value" not in c
    for path in ("$count(items)", "$", "", None):
        assert "json_path" not in clean_check(_kuma(jsonPath=path, expectedValue="x"))
