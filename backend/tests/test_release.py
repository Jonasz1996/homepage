"""Klaar voor een release: notes per tag, een sectie in CHANGELOG.md en de workflow die de release maakt."""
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
        assert "## Install" in tekst and "192.168." not in tekst


def test_release_workflow():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    # PyYAML leest de sleutel "on" als True.
    assert wf[True]["push"]["tags"] == ["v*"]
    run = "\n".join(s.get("run", "") for s in wf["jobs"]["release"]["steps"])
    assert "docs/releases/$TAG.md" in run and "--verify-tag" in run and "--prerelease" in run
