"""Ronde 20 nr. 7: elk punt dat ClusterForge in ! Aandacht kan zetten, staat in de tabel van docs/clusterforge.md."""
import inspect
import re
from pathlib import Path

from app import attention

DOC = Path(__file__).resolve().parents[2] / "docs" / "clusterforge.md"


def _keys() -> set[str]:
    src = "".join(inspect.getsource(f) for f in attention.SOURCES if f.__name__.startswith("clusterforge_"))
    return set(re.findall(r'item\(f?"(cf-[a-z-]+)', src))


def test_elk_clusterforge_punt_in_de_docs():
    keys = _keys()
    assert len(keys) >= 6, keys  # sync, nodes, flap, soc, unprotected, incident
    table = DOC.read_text().split("### Alles wat ClusterForge in ! Aandacht zet", 1)[1].split("\n#", 1)[0]
    missing = {k for k in keys if f"| `{k}` |" not in table}
    assert not missing, f"Niet in de tabel van docs/clusterforge.md: {sorted(missing)}"


def test_alle_clusterforge_bronnen_tellen_mee():
    """Een nieuwe clusterforge_-functie in attention.py moet ook in SOURCES staan, anders verschijnt ze nooit."""
    defined = {n for n, f in inspect.getmembers(attention, inspect.iscoroutinefunction) if n.startswith("clusterforge_")}
    assert defined == {f.__name__ for f in attention.SOURCES if f.__name__.startswith("clusterforge_")}
