"""Ronde 21: tags op tegels."""
import pytest

from app.schemas import MAX_TAGS, ServiceIn, clean_tags


def test_clean_tags():
    assert clean_tags([" Media ", "media", "#kritiek", "", "cluster:db", "  a   b "]) == ["Media", "kritiek", "cluster:db",
                                                                                      "a b"]
    assert clean_tags("x, y,,x") == ["x", "y"]
    assert clean_tags(["<script>", "ok"]) == ["ok"]
    assert clean_tags([str(i) for i in range(20)]) == [str(i) for i in range(MAX_TAGS)]
    assert clean_tags(None) == [] and clean_tags({"a": 1}) == []


def test_service_in():
    assert ServiceIn(group_id=1, name="x").tags is None  # niet meegegeven: ongewijzigd
    assert ServiceIn(group_id=1, name="x", tags=["a", "A"]).tags == ["a"]
    with pytest.raises(ValueError, match="Tag"):
        ServiceIn(group_id=1, name="x", tags=["<b>"])
    with pytest.raises(ValueError, match="Hoogstens"):
        ServiceIn(group_id=1, name="x", tags=[str(i) for i in range(11)])
    with pytest.raises(ValueError, match="32 tekens"):
        ServiceIn(group_id=1, name="x", tags=["x" * 33])


async def test_tags_bewaren_dupliceren_exporteren(authed):
    pid = (await authed.post("/api/pages", json={"name": "P"})).json()["id"]
    gid = (await authed.post("/api/groups", json={"page_id": pid, "name": "G"})).json()["id"]
    sid = (await authed.post("/api/services", json={"group_id": gid, "name": "Plex", "tags": ["media", "#kelder"]}
                             )).json()["id"]
    assert (await authed.get(f"/api/services/{sid}")).json()["tags"] == ["media", "kelder"]
    # Zonder tags in de PATCH blijven ze staan; met een lege lijst zijn ze weg.
    assert (await authed.patch(f"/api/services/{sid}", json={"group_id": gid, "name": "Plex 2"})).status_code == 200
    assert (await authed.get(f"/api/services/{sid}")).json()["tags"] == ["media", "kelder"]
    dup = (await authed.post(f"/api/services/{sid}/duplicate")).json()["id"]
    assert (await authed.get(f"/api/services/{dup}")).json()["tags"] == ["media", "kelder"]
    export = (await authed.get("/api/export")).text
    assert "tags:" in export and "- media" in export
    assert (await authed.patch(f"/api/services/{sid}", json={"group_id": gid, "name": "Plex", "tags": []})).status_code == 200
    assert (await authed.get(f"/api/services/{sid}")).json()["tags"] == []
    # Importeren neemt ze mee.
    yml = ("version: 1\npages:\n- name: T\n  groups:\n  - name: G\n    services:\n    - name: Jelly\n"
           "      tags: [media, '<x>']\n")
    r = await authed.post("/api/import", json={"yaml": yml})
    assert r.status_code == 200, r.text
    layout = (await authed.get("/api/layout")).json()
    jelly = [s for p in layout["pages"] for g in p["groups"] for s in g["services"] if s["name"] == "Jelly"]
    assert jelly[0]["tags"] == ["media"]
