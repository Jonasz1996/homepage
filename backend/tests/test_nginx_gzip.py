"""Ronde 5 nr. 8: nginx comprimeert wat het dashboard groot verstuurt (JSON van de API, de feed, SVG, de bundel), ook
als NPM ervoor staat. Leest deploy/nginx.conf zelf: zonder nginx te draaien."""

import re
from pathlib import Path

CONF = Path(__file__).resolve().parents[2] / "deploy" / "nginx.conf"


def _directive(name: str) -> list[str]:
    text = re.sub(r"#[^\n]*", "", CONF.read_text(encoding="utf-8"))
    m = re.search(rf"^\s*{name}\s+([^;]+);", text, re.M)
    assert m, f"{name} ontbreekt in deploy/nginx.conf"
    return m.group(1).split()


def test_gzip_aan_voor_de_juiste_types():
    assert _directive("gzip") == ["on"]
    types = set(_directive("gzip_types"))
    for t in ("application/json", "application/atom+xml", "image/svg+xml", "application/javascript", "text/css"):
        assert t in types, t
    assert int(_directive("gzip_min_length")[0]) <= 1024


def test_gzip_ook_achter_een_proxy():
    assert "any" in _directive("gzip_proxied")
