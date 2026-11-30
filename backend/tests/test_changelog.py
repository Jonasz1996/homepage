"""Ronde 6 nr. 6: het changelog klopt. Het dashboard onthoudt per gebruiker het hoogste nummer dat het al toonde,
dus een dubbel of verkeerd nummer verbergt nieuws of toont het opnieuw."""

import re
from datetime import date
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "changelog.js"
ENTRY = re.compile(r"""nr:\s*(\d+),\s*datum:\s*'([^']*)',\s*titel:\s*(['"])(.*?)\3,""", re.S)


def _entries() -> list[tuple[int, str, str]]:
    text = SRC.read_text(encoding="utf-8")
    found = [(int(m.group(1)), m.group(2), m.group(4)) for m in ENTRY.finditer(text)]
    # Elk item moet door de regex gevonden zijn: anders telt de test te weinig.
    assert len(found) == len(re.findall(r"\bnr:\s*\d+", text)), "een item heeft niet de vorm nr, datum, titel"
    return found


def test_changelog_has_entries():
    assert len(_entries()) > 50


def test_numbers_unique_and_descending():
    nrs = [nr for nr, _, _ in _entries()]
    assert len(nrs) == len(set(nrs)), f"dubbele nummers: {sorted({n for n in nrs if nrs.count(n) > 1})}"
    assert nrs == sorted(nrs, reverse=True), "het nieuwste item (hoogste nr) moet bovenaan"


def test_dates_valid_and_not_increasing():
    dates = [date.fromisoformat(d) for _, d, _ in _entries()]
    assert all(a >= b for a, b in zip(dates, dates[1:])), "een ouder item heeft een latere datum"


def test_titles_not_empty():
    assert all(t.strip() for _, _, t in _entries())


def test_latest_nr_gelijk():
    """Ronde 8 nr. 1: changelog-nr.js draagt het hoogste nummer, zodat de hoofdbundel changelog.js niet nodig heeft.
    Een nieuw item zonder dat nummer op te hogen, toont het nieuws nooit."""
    text = (SRC.parent / "changelog-nr.js").read_text(encoding="utf-8")
    m = re.search(r"export const LATEST_NEWS = (\d+)", text)
    assert m, "LATEST_NEWS ontbreekt in changelog-nr.js"
    assert int(m.group(1)) == max(nr for nr, _, _ in _entries()), "zet LATEST_NEWS in changelog-nr.js op het hoogste nr"
