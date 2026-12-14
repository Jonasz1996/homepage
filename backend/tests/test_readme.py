"""Ronde 2 nr. 10: de inhoudstafel van de README en de verwijzingen naar docs/ kloppen (een kop hernoemd = rood)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _slug(title: str) -> str:
    """Het anker dat GitHub van een kop maakt."""
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def _anchors(text: str) -> set[str]:
    out, seen, code = set(), {}, False
    for line in text.splitlines():
        if line.startswith("```"):
            code = not code
        m = None if code else re.match(r"^#{1,6} (.+)$", line)
        if m:
            s = _slug(m.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            out.add(f"{s}-{n}" if n else s)
    return out


def test_readme_links():
    for name in ("README.md", "README.nl.md", "docs/handleiding.md", "SECURITY.md", "CHANGELOG.md", "docs/authentik.md", "docs/clusterforge.md", "docs/statuspagina.md",
                 "docs/meldingen.md", "docs/backups.md", "docs/checks.md", "docs/integraties.md",
                 "docs/api.md", "docs/overstap-kuma.md"):
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        anchors = _anchors(text)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            file, _, anchor = target.partition("#")
            dest = (path.parent / file).resolve() if file else path
            assert dest.exists(), f"{name}: {target} bestaat niet"
            if anchor:
                assert anchor in (anchors if dest == path else _anchors(dest.read_text(encoding="utf-8"))), \
                    f"{name}: geen kop voor #{anchor}"
    readme = (ROOT / "docs" / "handleiding.md").read_text(encoding="utf-8")
    assert "## Inhoud" in readme[:3000] and "(authentik.md)" in readme[:3000] and "(clusterforge.md)" in readme[:3500]
    assert "(statuspagina.md)" in readme[:3500] and "(meldingen.md)" in readme[:3500]
    assert "(backups.md)" in readme[:3500] and "(checks.md)" in readme[:3800]
    assert "(integraties.md)" in readme[:4000]
    # De publieke README (Engels) en de Nederlandse: zelfde opbouw (startpagina jbogaert-labs, 14/12), wijzen naar
    # de docs-site en SECURITY.md, en de screenshots bestaan.
    koppen = {}
    for name in ("README.md", "README.nl.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "https://docs.jbogaert.be/homepage/" in text and "SECURITY.md" in text
        koppen[name] = re.findall(r"^## ", text, re.M)
        for img in re.findall(r'(docs/assets/[\w./-]+\.(?:png|svg))', text):
            assert (ROOT / img).exists(), f"{name}: {img}"
    assert len(koppen["README.md"]) == len(koppen["README.nl.md"]) == 9


def test_licentie_agpl():
    lic = (ROOT / "LICENSE").read_text()
    assert lic.startswith("GNU AFFERO GENERAL PUBLIC LICENSE") and "Version 3, 19 November 2007" in lic
    for f in ("README.md", "README.nl.md"):
        assert "](LICENSE)" in (ROOT / f).read_text(), f
