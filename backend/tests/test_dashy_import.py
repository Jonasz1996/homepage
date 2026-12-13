"""Ronde 14 nr. 4: de conf.yml van Dashy importeren."""
import pytest
from fastapi import HTTPException

from app.routers.importexport import parse_import, preview_service
from app.schemas import clean_check

CONF = """
pageInfo:
  title: Thuis
appConfig:
  statusCheck: true
sections:
  - name: Media
    icon: fas fa-film
    items:
      - title: Plex
        description: films
        icon: hl-plex
        url: https://plex.example
        statusCheckAllowInsecure: true
        statusCheckAcceptCodes: '401'
      - title: Jellyfin
        icon: favicon
        url: https://jelly.example
        statusCheck: false
      - title: Sonarr
        icon: si-sonarr
        url: https://sonarr.example
        statusCheckUrl: http://192.168.40.30:8989/ping
        subItems:
          - title: Radarr
            url: https://radarr.example
            icon: https://radarr.example/logo.png
  - name: Leeg
  - 12
"""


def test_omzetten():
    [(page, groups)] = parse_import(CONF)
    assert page == "Thuis" and [g for g, _ in groups] == ["Media", "Leeg"]
    by = {s["name"]: s for s in groups[0][1]}
    assert list(by) == ["Plex", "Jellyfin", "Sonarr", "Radarr"]
    plex = by["Plex"]
    assert plex["icon"] == "plex" and plex["description"] == "films" and plex["url"] == "https://plex.example"
    check = clean_check(plex["check"])  # de echte validatie, zoals bij het importeren
    assert check["type"] == "http" and check["target"] == "https://plex.example"
    assert check["insecure"] is True and check["accept"] == "401"
    assert by["Jellyfin"]["check"] == {} and by["Jellyfin"]["icon"] is None
    assert by["Sonarr"]["check"]["target"] == "http://192.168.40.30:8989/ping" and by["Sonarr"]["icon"] == "si-sonarr"
    assert by["Radarr"]["icon"] == "https://radarr.example/logo.png" and by["Radarr"]["check"]["type"] == "http"
    assert preview_service(plex)["check"] == "http https://plex.example"


def test_zonder_statuscheck():
    [(page, [(_, svcs)])] = parse_import("sections:\n  - name: A\n    items:\n      - title: X\n        url: https://x.example\n")
    assert page == "Dashy" and svcs[0]["check"] == {}


def test_zonder_sections():
    with pytest.raises(HTTPException) as e:
        parse_import("sections: []\n")
    assert e.value.status_code == 400 and "Dashy" in e.value.detail


async def test_api(authed):
    r = await authed.post("/api/import", json={"yaml": CONF})
    assert r.status_code == 200, r.text
    assert r.json()["services"] == 4
    layout = (await authed.get("/api/layout")).json()
    page = next(p for p in layout["pages"] if p["name"] == "Thuis")
    checks = {s["name"]: s["check"] for g in page["groups"] for s in g["services"]}
    assert checks["Plex"]["type"] == "http" and not checks["Jellyfin"]
