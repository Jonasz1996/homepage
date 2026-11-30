"""Ronde 8 nr. 7: de Content-Security-Policy blijft streng. Leest deploy/nginx-headers.conf en de bronnen van de
frontend zelf, zonder nginx of een build: een inline script of eval zou de CSP anders stil doen versoepelen."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _csp() -> dict[str, list[str]]:
    text = (ROOT / "deploy" / "nginx-headers.conf").read_text(encoding="utf-8")
    m = re.search(r'add_header Content-Security-Policy "([^"]+)" always;', text)
    assert m, "geen Content-Security-Policy in nginx-headers.conf"
    out = {}
    for part in m.group(1).split(";"):
        name, *values = part.split()
        out[name] = values
    return out


def test_csp_streng():
    csp = _csp()
    assert csp["default-src"] == ["'self'"]
    assert csp["script-src"] == ["'self'"], "geen inline scripts, eval of andere bronnen voor scripts"
    assert csp["frame-ancestors"] == ["'none'"] and csp["base-uri"] == ["'self'"]
    assert csp["form-action"] == ["'self'"] and csp["connect-src"] == ["'self'"]
    for name, values in csp.items():
        assert "*" not in values and "'unsafe-eval'" not in values, name
        if name != "style-src":  # Svelte zet inline stijlen; scripts nooit
            assert "'unsafe-inline'" not in values, name


def test_andere_headers():
    text = (ROOT / "deploy" / "nginx-headers.conf").read_text(encoding="utf-8")
    for header in ("X-Content-Type-Options nosniff", "Referrer-Policy same-origin", "X-Frame-Options DENY"):
        assert f"add_header {header} always;" in text, header


def test_geen_inline_scripts_in_index():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    for tag in re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S):
        assert not tag.strip(), "inline script in index.html: de CSP blokkeert het"
    assert all("src=" in t for t in re.findall(r"<script\b[^>]*>", html))
    assert not re.search(r"\son[a-z]+\s*=", html), "een on...=-attribuut is ook een inline script"


def test_geen_eval_in_de_frontend():
    bad = []
    for f in (ROOT / "frontend" / "src").rglob("*"):
        if f.suffix in (".js", ".svelte") and f.is_file():
            text = f.read_text(encoding="utf-8")
            if re.search(r"\bnew Function\s*\(|(?<![.\w])eval\s*\(|setTimeout\(\s*['\"]", text):
                bad.append(f.name)
    assert bad == [], f"eval of iets wat erop lijkt (de CSP blokkeert het): {bad}"
