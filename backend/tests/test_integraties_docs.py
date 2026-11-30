"""Ronde 9 nr. 9: elke soort integratie heeft uitleg bij zijn instellingen en staat in docs/integraties.md."""

import re
from pathlib import Path

from app.integrations import REGISTRY
from app.integrations.templates import TEMPLATES

DOC = Path(__file__).resolve().parents[2] / "docs" / "integraties.md"


def _sections() -> dict[str, str]:
    text = DOC.read_text(encoding="utf-8")
    parts = re.split(r"^## (\S+)\s*$", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def test_elke_integratie_heeft_uitleg():
    for name, cls in REGISTRY.items():
        assert cls.label, name
        assert cls.config_help, f"{name}: geen uitleg bij de instellingen (config_help)"
        for k, v in {**cls.config_help, **cls.secret_help}.items():
            assert isinstance(v, str) and v.strip(), f"{name}: geen uitleg bij {k}"


def test_elke_integratie_staat_in_de_docs():
    secs = _sections()
    assert set(secs) == set(REGISTRY), f"docs/integraties.md mist {set(REGISTRY) - set(secs)} of heeft te veel {set(secs) - set(REGISTRY)}"
    for name, cls in REGISTRY.items():
        for k in [*cls.config_help, *cls.secret_help]:
            assert f"`{k}`" in secs[name], f"docs/integraties.md, {name}: instelling of sleutel `{k}` ontbreekt"
        assert f"[`{name}`](#{name})" in DOC.read_text(encoding="utf-8"), f"{name} ontbreekt in de tabel"


def test_sjablonen_wijzen_naar_een_integratie_of_eigen_api():
    for key, t in TEMPLATES.items():
        # Zonder soort is het een eigen API (rest) met calls.
        assert t.get("kind", "rest") in REGISTRY, f"sjabloon {key}: soort {t.get('kind')} bestaat niet"
