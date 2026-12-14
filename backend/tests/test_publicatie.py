"""Eerste publicatie naar jbogaert-labs/homepage (Jonas 14/12): wat de publish-workflow van de organisatie
(jbogaert-labs/.github publish-to-public.yml) met deze repo doet, hier nagebootst. Zo faalt een nieuw intern adres of
een verwijzing naar de dev-repo al in de tests, niet pas bij de dry-run."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
# Zelfde patroon als blocked_patterns in publish-to-public.yml.
BLOKKEER = re.compile(r"(^|[^0-9])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}"
                      r"|jbogaert\.be|pikaosz4|Jonasz1996")
# Wat de workflow altijd weglaat, naast .publicignore.
ALTIJD = [".git/", ".claude/", "CLAUDE.md", ".env", ".env.*", "*.pem", "*.key", ".github/workflows/",
          ".github/public-workflows/", ".publicignore", ".release-allow"]


def _weg(path: str, patronen: list[str]) -> bool:
    """Eenvoudige rsync-exclude: /a/b/ = vanaf de root, a/ = een map waar ook, anders een naam (glob)."""
    delen = path.split("/")
    for p in patronen:
        anker, p = p.startswith("/"), p.lstrip("/")
        map_ = p.endswith("/")
        p = p.rstrip("/")
        if "/" in p or anker:
            n = p.count("/") + 1
            kandidaten = ["/".join(delen[:n])] if anker else ["/".join(delen[i:i + n]) for i in range(len(delen))]
            if any(Path(k).match(p) and (not map_ or len(delen) > n or anker) for k in kandidaten):
                return True
        elif any(Path(d).match(p) for d in (delen[:-1] if map_ else delen)):
            return True
    return False


def _patronen(f: str) -> list[str]:
    return [r.strip() for r in (ROOT / f).read_text().splitlines() if r.strip() and not r.startswith("#")]


def _bestanden() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("geen git-checkout")
    return [f for f in out.splitlines() if f]


def test_export_heeft_geen_interne_adressen():
    weg = ALTIJD + _patronen(".publicignore")
    toegelaten = [re.compile(p) for p in (ROOT / ".release-allow").read_text().splitlines()]
    treffers, mee = [], []
    for f in _bestanden():
        if _weg(f, weg) or not (ROOT / f).is_file():
            continue
        mee.append(f)
        data = (ROOT / f).read_bytes()
        if b"\0" in data[:8000]:
            continue  # grep -I: binaire bestanden niet
        for n, regel in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            hit = f"/tmp/export/{f}:{n}:{regel}"
            if BLOKKEER.search(regel) and not any(a.search(hit) for a in toegelaten):
                treffers.append(hit[:200])
    assert not treffers, "\n".join(treffers[:30])
    # Wat er zeker in moet, en wat er zeker uit moet.
    assert {"README.md", "LICENSE", "CHANGELOG.md", "Dockerfile", "compose.yaml", "mkdocs.yml"} <= set(mee)
    assert not any(f.startswith(("backend/tests/", "e2e/", ".github/workflows/")) or f == "BACKLOG.md" for f in mee)


def test_release_allow_is_streng():
    """grep -vEf: een lege regel of een commentaarregel zou elke treffer (met '# ') wegfilteren."""
    regels = (ROOT / ".release-allow").read_text().splitlines()
    assert regels and all(r.strip() and not r.startswith("#") for r in regels)
    for r in regels:
        re.compile(r)
        assert not re.search(r, "/tmp/export/x.py:1:host = 192.168.113.5"), r  # een echt LAN-adres blijft geblokkeerd
        assert not re.search(r, "/tmp/export/x.md:1:https://home.jbogaert.be"), r
        assert not re.search(r, "/tmp/export/x.md:1:https://github.com/Jonasz1996/homepage"), r


def test_changelog_heeft_sectie_voor_de_versie():
    v = re.search(r'^version = "([^"]+)"', (ROOT / "backend" / "pyproject.toml").read_text(), re.M).group(1)
    assert re.search(rf"^## \[?{re.escape(v)}\]?", (ROOT / "CHANGELOG.md").read_text(), re.M), v


def test_publiceer_workflow():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "publiceer.yml").read_text())
    trig = wf[True]["workflow_dispatch"]["inputs"]  # yaml leest "on" als True
    assert trig["version"]["required"] is True and trig["dry_run"]["type"] == "boolean"
    assert trig["dry_run"]["default"] is True
    job = wf["jobs"]["publish"]
    assert job["uses"] == "jbogaert-labs/.github/.github/workflows/publish-to-public.yml@main"
    assert job["with"]["public_repo"] == "jbogaert-labs/homepage"
    assert job["with"]["dry_run"] == "${{ inputs.dry_run }}"
    assert job["secrets"] == {"RELEASE_APP_PRIVATE_KEY": "${{ secrets.RELEASE_APP_PRIVATE_KEY }}"}


def test_publieke_release_workflow():
    """In de publieke repo: alleen bij een gepubliceerde release; images naar GHCR en docs naar Pages, met eigen jobs
    (niet public-release.yml met image:false/docs:false)."""
    text = (ROOT / ".github" / "public-workflows" / "release.yml").read_text()
    wf = yaml.safe_load(text)
    assert wf[True] == {"release": {"types": ["published"]}}
    assert "public-release.yml" not in text
    image = wf["jobs"]["image"]
    assert {m["target"] for m in image["strategy"]["matrix"]["include"]} == {"app", "web"}
    assert image["permissions"]["packages"] == "write"
    assert "deploy-pages" in str(wf["jobs"]["docs"]["steps"]) and wf["jobs"]["docs"]["permissions"]["pages"] == "write"
