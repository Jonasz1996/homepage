"""Ronde 11 nr. 9: de security-headers van nginx. nginx erft add_header niet in een location die zelf add_header
gebruikt: zo'n location zonder de snippet stuurt stil geen CSP of nosniff meer. Leest de bestanden, zonder nginx."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEADERS = (ROOT / "deploy" / "nginx-headers.conf").read_text(encoding="utf-8")
CONF = (ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
SNIPPET = "include snippets/homepage-headers.conf;"


def _locations(text: str) -> list[tuple[str, str]]:
    """(kop, inhoud zonder geneste blokken) van elke location."""
    out = []
    for m in re.finditer(r"location\s+([^{]+)\{", text):
        depth, i, own = 1, m.end(), []
        while depth and i < len(text):
            c = text[i]
            depth += (c == "{") - (c == "}")
            if depth == 1 and c not in "{}":
                own.append(c)
            i += 1
        out.append((m.group(1).strip(), "".join(own)))
    return out


def test_alle_headers_met_always():
    lines = [x.strip() for x in HEADERS.splitlines() if x.strip().startswith("add_header")]
    assert lines and all(x.endswith(" always;") for x in lines), "elke header ook bij fouten (always)"
    for name in ("Content-Security-Policy", "X-Content-Type-Options", "Referrer-Policy", "X-Frame-Options",
                 "Permissions-Policy"):
        assert any(x.startswith(f"add_header {name} ") for x in lines), name


def test_permissions_policy_dicht():
    m = re.search(r'add_header Permissions-Policy "([^"]+)" always;', HEADERS)
    assert m
    rules = dict(part.strip().split("=", 1) for part in m.group(1).split(","))
    for feature in ("camera", "microphone", "geolocation", "payment", "usb"):
        assert rules.get(feature) == "()", feature


def test_elke_location_met_eigen_headers_neemt_de_snippet_mee():
    locs = _locations(CONF)
    assert len(locs) >= 5 and sum("add_header" in body for _, body in locs) >= 4
    for head, body in locs:
        if "add_header" in body:
            assert SNIPPET in body, f"location {head}: add_header zonder {SNIPPET}"


def test_de_controle_vangt_een_vergeten_snippet():
    broken = CONF.replace("        include snippets/homepage-headers.conf;\n        add_header Cache-Control \"public, immutable\";",
                          "        add_header Cache-Control \"public, immutable\";")
    assert broken != CONF
    bad = [h for h, b in _locations(broken) if "add_header" in b and SNIPPET not in b]
    assert bad == ["/assets/"]


def test_coop_en_geen_versie_in_server():
    """Testronde 13/12 nr. 10: COOP erbij, geen nginx-versie, uvicorn zonder eigen Server-header."""
    assert "add_header Cross-Origin-Opener-Policy same-origin always;" in HEADERS
    assert "server_tokens off;" in HEADERS
    for f in ("deploy/homepage-api.service", "deploy/docker/app-entrypoint.sh"):
        assert "--no-server-header" in (ROOT / f).read_text(encoding="utf-8"), f
