"""Ronde 12 nr. 9: elk veld van een check staat in de tabel "Alle velden" van docs/checks.md, en omgekeerd."""

import re
from pathlib import Path

from app.schemas import CHECK_TYPES, CheckIn

DOC = Path(__file__).resolve().parents[2] / "docs" / "checks.md"


def _rows() -> dict[str, str]:
    text = DOC.read_text(encoding="utf-8")
    part = text.split("## Alle velden", 1)[1].split("\n## ", 1)[0]
    return {m.group(1): m.group(2) for m in re.finditer(r"^\| `([a-z_]+)` \| ([^|]+) \|", part, flags=re.M)}


def test_elk_veld_staat_in_de_docs():
    rows = _rows()
    fields = set(CheckIn.model_fields)
    assert fields - set(rows) == set(), f"docs/checks.md (Alle velden) mist {sorted(fields - set(rows))}"
    assert set(rows) - fields == set(), f"docs/checks.md noemt velden die niet (meer) bestaan: {sorted(set(rows) - fields)}"


def test_bij_welke_soort_klopt():
    """De kolom "Bij" noemt alleen echte soorten (of "alle", of "tcp met TLS")."""
    known = set(CHECK_TYPES) | {"alle", "tcp met TLS"}
    for field, bij in _rows().items():
        for kind in (k.strip() for k in bij.split(",")):
            assert kind in known, f"{field}: onbekende soort {kind!r}"


def test_elke_soort_staat_in_de_type_regel():
    row = DOC.read_text(encoding="utf-8").split("| `type` |", 1)[1].split("\n", 1)[0]
    for kind in CHECK_TYPES:
        assert f"`{kind}`" in row, kind


def test_elk_protocol_staat_in_per_protocol():
    """Ronde 18 nr. 10: elk protocol heeft een rij in "Per protocol"."""
    from app.schemas import PROTOCOL_TYPES
    part = DOC.read_text(encoding="utf-8").split("### Per protocol", 1)[1].split("\n## ", 1)[0]
    rows = set(re.findall(r"^\| `([a-z]+)` \|", part, flags=re.M))
    assert rows == set(PROTOCOL_TYPES)
