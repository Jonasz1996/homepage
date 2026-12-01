"""Ronde 14 nr. 9: docs/importeren.md noemt de echte grenzen, en de links in docs/ wijzen naar bestaande bestanden."""
import re
from pathlib import Path

from app.routers import importexport as ie

DOCS = Path(__file__).resolve().parents[2] / "docs"


def test_grenzen_kloppen():
    text = (DOCS / "importeren.md").read_text()
    want = f"{ie.IMPORT_MAX_SERVICES} tegels, {ie.IMPORT_MAX_GROUPS} groepen en {ie.IMPORT_MAX_PAGES} pagina's"
    assert want in text
    assert f"hoogstens {ie.WALK_DEPTH} niveaus" in text


def test_links_in_docs():
    for md in DOCS.glob("*.md"):
        for target in re.findall(r"\]\(([^)#:]+\.md)(?:#[^)]*)?\)", md.read_text()):
            assert (md.parent / target).exists(), f"{md.name} linkt naar {target}, dat bestaat niet"
