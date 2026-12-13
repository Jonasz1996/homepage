"""Ronde 10 nr. 8: elke route zonder login staat in docs/api.md. Een nieuwe route die vergeet current_user te vragen,
valt zo meteen op, in plaats van stil open te staan."""

import re
from pathlib import Path

from fastapi.routing import APIRoute, APIWebSocketRoute

from app.main import app

DOC = Path(__file__).parents[2] / "docs/api.md"
LOGIN = {"current_user", "current_session"}


def _routes():
    for r in app.router.routes:
        yield from getattr(getattr(r, "original_router", None), "routes", None) or [r]


def _deps(dep, acc: set) -> set:
    for sub in dep.dependencies:
        acc.add(getattr(sub.call, "__name__", ""))
        _deps(sub, acc)
    return acc


def _open() -> set[str]:
    out = set()
    for r in _routes():
        if isinstance(r, (APIRoute, APIWebSocketRoute)) and not _deps(r.dependant, set()) & LOGIN:
            for m in getattr(r, "methods", None) or ["WS"]:
                out.add(f"{m} {r.path}")
    return out


def _documented() -> set[str]:
    out = set()
    for cell in re.findall(r"`([^`]+)`", DOC.read_text(encoding="utf-8")):
        if re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE|WS) /(api|\.well-known)/\S+", cell):
            out.add(cell)
    return out


def test_elke_open_route_staat_in_de_docs():
    missing = _open() - _documented()
    assert not missing, f"route(s) zonder login die niet in docs/api.md staan: {sorted(missing)}"


def test_docs_noemen_geen_routes_die_login_vragen():
    extra = _documented() - _open()
    assert not extra, f"docs/api.md noemt route(s) die (nu) een login vragen of niet bestaan: {sorted(extra)}"


def test_een_route_met_login_telt_niet_als_open():
    assert "GET /api/layout" not in _open() and "GET /api/healthz" in _open()
