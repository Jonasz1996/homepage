"""Ronde 13 nr. 10: in de voorvertoning uitvinken wat je niet importeert."""
import yaml

from app.routers.importexport import parse_import, without

DOC = yaml.safe_dump([{"A": [{"a1": {"href": "http://a1"}}, {"a2": {"href": "http://a2"}}]},
                      {"B": [{"b1": {"href": "http://b1"}}]},
                      {"Leeg": []}])


def _names(parsed):
    return [(g, [s["name"] for s in svcs]) for _, groups in parsed for g, svcs in groups]


def test_without():
    p = parse_import(DOC)
    assert without(p, []) is p
    assert _names(without(p, ["0.0.1"])) == [("A", ["a1"]), ("B", ["b1"]), ("Leeg", [])]
    # Een groep die leeg wordt door uitvinken valt weg; een groep die al leeg was blijft.
    assert _names(without(p, ["0.1.0"])) == [("A", ["a1", "a2"]), ("Leeg", [])]
    assert _names(without(p, ["9.9.9", "x"])) == _names(p)


async def test_api(authed):
    r = await authed.post("/api/import", json={"yaml": DOC, "page_name": "Gekozen", "skip": ["0.0.0", "0.1.0"]})
    assert r.status_code == 200, r.text
    assert (r.json() | {"page_id": 0}) == {"groups": 2, "services": 1, "page_id": 0}
    layout = (await authed.get("/api/layout")).json()
    page = next(p for p in layout["pages"] if p["name"] == "Gekozen")
    assert [(g["name"], [s["name"] for s in g["services"]]) for g in page["groups"]] == [("A", ["a2"]), ("Leeg", [])]


async def test_alles_uitgevinkt(authed):
    one = yaml.safe_dump([{"A": [{"a1": {"href": "http://a1"}}]}])
    r = await authed.post("/api/import", json={"yaml": one, "skip": ["0.0.0"]})
    assert r.status_code == 400 and "Niets aangevinkt" in r.json()["detail"]


async def test_page_id_van_de_import(authed):
    """Ronde 15 nr. 3: de import zegt op welke pagina de tegels kwamen; het dashboard springt erheen."""
    r = (await authed.post("/api/import", json={"yaml": DOC, "page_name": "Hierheen"})).json()
    page = next(p for p in (await authed.get("/api/layout")).json()["pages"] if p["name"] == "Hierheen")
    assert r["page_id"] == page["id"]
