"""Ronde 25: bookmarks.yaml van homepage.dev, Dashy-export, Authentik-tokens, statuspagina, ClusterForge-tags."""
from .test_clusterforge_beheer import cfn  # noqa: F401 (fixture)

BOOKMARKS = """
- Developer:
    - Github:
        - abbr: GH
          href: https://github.com/
          icon: github.png
          description: code
    - Kwaad:
        - abbr: JS
          href: javascript:alert(1)
- Social:
    - Reddit:
        - icon: reddit.png
          href: https://reddit.com/
    - Sub:
        - Dieper:
            - href: https://diep.example
"""


def test_homepage_bookmarks_parse():
    from app.routers.importexport import _parse_import
    pages = _parse_import(BOOKMARKS)
    groups = dict(pages[0][1])
    assert list(groups) == ["Developer", "Social", "Social / Sub"]
    gh, kwaad = groups["Developer"]
    assert (gh["name"], gh["url"], gh["icon"], gh["description"], gh["check"]) == (
        "Github", "https://github.com/", "github.png", "code", {})
    assert kwaad["url"] is None  # geen javascript:
    assert groups["Social / Sub"][0]["url"] == "https://diep.example"


def test_services_yaml_blijft_werken():
    from app.routers.importexport import _parse_import
    pages = _parse_import("- Media:\n    - Plex:\n        href: https://plex\n        siteMonitor: https://plex\n")
    plex = pages[0][1][0][1][0]
    assert plex["name"] == "Plex" and plex["check"]["type"] == "http"


async def test_homepage_bookmarks_import(authed):
    r = await authed.post("/api/import", json={"yaml": BOOKMARKS})
    assert r.status_code == 200, r.text
    lay = (await authed.get("/api/layout")).json()
    names = {s["name"]: s for p in lay["pages"] for g in p["groups"] for s in g["services"]}
    assert names["Github"]["url"] == "https://github.com/" and names["Kwaad"]["url"] is None
