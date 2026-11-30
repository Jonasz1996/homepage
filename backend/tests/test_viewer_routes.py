"""Ronde 4 nr. 2: elke regel voor kijkers (viewer.ALLOWED) en elk pad in viewer.ALWAYS hoort bij een echte route. Een
tikfout in een regel valt anders pas op als een kijker iets mist (of als een hernoemde route stil open blijft)."""

import re

from fastapi.routing import APIRoute, APIWebSocketRoute

from app import viewer
from app.main import app


def _routes():
    """Ook de routes van de routers die main.py met include_router toevoegt (zoals test_open_routes)."""
    for r in app.router.routes:
        yield from getattr(getattr(r, "original_router", None), "routes", None) or [r]


def _examples() -> list[tuple[str, str]]:
    """(methode, voorbeeldpad) voor elke route: {param} wordt "1", {param:path} wordt "a/b"."""
    out = []
    for r in _routes():
        if isinstance(r, APIRoute):
            path = re.sub(r"\{[^}]+:path\}", "a/b", r.path)
            path = re.sub(r"\{[^}]+\}", "1", path)
            out += [(m, path) for m in r.methods]
        elif isinstance(r, APIWebSocketRoute):
            out.append(("WS", re.sub(r"\{[^}]+\}", "1", r.path)))
    return out


def test_elke_kijkersregel_bestaat():
    routes = _examples()
    for method, rx in viewer.ALLOWED:
        hits = [p for m, p in routes if m == method and rx.fullmatch(p)]
        assert hits, f"geen route voor {method} {rx.pattern}"


def test_always_alleen_bestaande_paden():
    paths = {p for _, p in _examples()}
    # De vaste namen in ALWAYS (zonder de jokers push/.*, hooks/.*, openbaar/.*) moeten bestaan.
    for name in ("state", "setup", "login", "logout", "herstel", "password/nieuw", "totp/enroll", "totp/enable"):
        assert f"/api/auth/{name}" in paths, name
    for name in ("", "/start", "/callback", "/link"):
        assert f"/api/auth/oidc{name}" in paths, name
    assert "/api/healthz" in paths
    assert any(p.startswith("/api/openbaar/") for p in paths) and any(p.startswith("/api/push/") for p in paths)
