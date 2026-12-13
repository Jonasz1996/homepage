"""De documentatiesite (mkdocs.yml + website/): elke pagina in het Engels en het Nederlands."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _nav() -> list[str]:
    # mkdocs.yml gebruikt geen !!python-tags: safe_load volstaat.
    cfg = yaml.safe_load((ROOT / "mkdocs.yml").read_text())
    assert cfg["docs_dir"] == "website"
    return [next(iter(item.values())) for item in cfg["nav"]]


def test_elke_pagina_in_beide_talen():
    pages = _nav()
    assert {"index.md", "install.md", "configuration.md", "backup.md", "updating.md", "faq.md"} <= set(pages)
    for page in pages:
        en = ROOT / "website" / page
        nl = en.with_name(en.stem + ".nl.md")
        assert en.is_file() and nl.is_file(), page


def test_geen_eigen_adressen():
    for f in (ROOT / "website").glob("*.md"):
        text = f.read_text()
        assert "192.168." not in text and "10.0." not in text, f.name
