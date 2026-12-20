"""Klaar voor een release: notes per tag, een sectie in CHANGELOG.md en de controle bij een gepubliceerde release."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_notes_voor_elke_versie_in_de_changelog():
    log = (ROOT / "CHANGELOG.md").read_text()
    versies = re.findall(r"^## \[(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)\]", log, re.M)
    assert "0.9.0" in versies
    for v in versies:
        assert f"[{v}]: https://github.com/" in log, v
        notes = ROOT / "docs" / "releases" / f"v{v}.md"
        assert notes.is_file(), notes.name
        tekst = notes.read_text()
        # Sinds 0.10.0 een sectie "Updating" in plaats van "Install" (de installatie staat in de docs).
        assert ("## Install" in tekst or "## Updating" in tekst) and "192.168." not in tekst


def test_release_workflow():
    """Vaste regel (Jonas 14/12): de workflow draait op een gepubliceerde release; zelf maakt hij er geen."""
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    wf = yaml.safe_load(text)
    # PyYAML leest de sleutel "on" als True.
    assert wf[True] == {"release": {"types": ["published"]}}
    assert wf["permissions"] == {"contents": "read"}
    assert "gh release create" not in text and "docs/releases/$TAG.md" in text
