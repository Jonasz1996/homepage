"""Ronde 15 nr. 9: elke soort integratie, elke instelling (config_help) en elk geheim (secret_help) staat in
docs/integraties.md. Een nieuwe instelling zonder uitleg laat deze test falen."""
from pathlib import Path

from app.integrations import REGISTRY

DOC = (Path(__file__).resolve().parents[2] / "docs" / "integraties.md").read_text()


def test_elke_soort():
    assert [n for n in REGISTRY if f"`{n}`" not in DOC] == []


def test_elke_instelling_en_elk_geheim():
    missing = {n: [k for k in [*(c.config_help or {}), *(c.secret_help or {})] if k != "url" and f"`{k}`" not in DOC]
               for n, c in REGISTRY.items()}
    assert {n: ks for n, ks in missing.items() if ks} == {}
