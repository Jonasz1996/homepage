"""Plugins Huisstijl en Loginscherm (Jonas, 2026-12-07)."""
import pyotp  # noqa: F401 - zelfde fixtures als de andere tests

from app import plugins

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


async def test_standaard_aan_en_leeg(authed):
    r = await authed.get("/api/huisstijl")
    assert r.status_code == 200
    d = r.json()
    assert all(d["plugins"].values()) and {"huisstijl", "loginscherm"} <= set(d["plugins"]) and d["accent"] is None and d["logo"] is None


async def test_kleur_en_naam(authed):
    r = await authed.put("/api/huisstijl", json={"accent": "#1E90FF", "titel": " Jonas\x07 lab "})
    assert r.status_code == 200, r.text
    assert r.json()["accent"] == "#1e90ff" and r.json()["titel"] == "Jonas lab"
    for bad in ("red", "#12345", "#gggggg", "rgb(1,2,3)", "#1234567"):
        assert (await authed.put("/api/huisstijl", json={"accent": bad})).status_code == 422, bad
    assert (await authed.put("/api/huisstijl", json={"titel": "x" * 41})).status_code == 422
    r = await authed.put("/api/huisstijl", json={"accent": "", "titel": ""})
    assert r.json()["accent"] is None and r.json()["titel"] is None


async def test_logo_upload_alleen_beelden(authed):
    assert (await authed.post("/api/huisstijl/logo", content=SVG)).status_code == 415
    assert (await authed.post("/api/huisstijl/logo", content=b"")).status_code == 400
    assert (await authed.post("/api/huisstijl/logo", content=PNG + b"x" * 600_000)).status_code == 413
    r = await authed.post("/api/huisstijl/logo", content=PNG)
    assert r.status_code == 200, r.text
    url = r.json()["logo"]["url"]
    img = await authed.get(url)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"
    assert (await authed.get("/api/huisstijl/logo/" + "0" * 64)).status_code == 404
    assert (await authed.delete("/api/huisstijl/logo")).json()["logo"] is None


async def test_loginscherm_zonder_login(authed, client):
    await authed.put("/api/huisstijl", json={"accent": "#ff8800", "titel": "Lab"})
    sha_url = (await authed.post("/api/huisstijl/logo", content=PNG)).json()["logo"]["url"]
    sha = sha_url.rsplit("/", 1)[1]
    await authed.post("/api/auth/logout")
    d = (await authed.get("/api/openbaar/huisstijl")).json()
    assert d == {"aan": True, "accent": "#ff8800", "titel": "Lab", "logo": f"/api/openbaar/huisstijl/logo/{sha}"}
    assert (await authed.get(d["logo"])).status_code == 200
    # Niets anders van het dashboard: geen plugins, geen bron van het logo.
    assert set(d) == {"aan", "accent", "titel", "logo"}
    assert (await authed.get("/api/huisstijl")).status_code == 401


async def test_plugin_uit(authed):
    r = await authed.put("/api/plugins/loginscherm", json={"aan": False})
    assert r.status_code == 200, r.text
    aan = {p["key"]: p["aan"] for p in r.json()}
    assert aan["loginscherm"] is False and all(v for k, v in aan.items() if k != "loginscherm")
    d = (await authed.get("/api/openbaar/huisstijl")).json()
    assert d["aan"] is False and d["accent"] is None
    await authed.put("/api/plugins/huisstijl", json={"aan": False})
    assert (await authed.put("/api/huisstijl", json={"accent": "#000000"})).status_code == 404
    assert (await authed.post("/api/huisstijl/logo", content=PNG)).status_code == 404
    assert (await authed.get("/api/huisstijl")).json()["actief"] is False
    assert (await authed.put("/api/plugins/bestaat-niet", json={"aan": True})).status_code == 404
    audit = (await authed.get("/api/auth/audit")).json()
    rows = audit["items"] if isinstance(audit, dict) else audit
    assert any(a["action"] == "plugin" for a in rows)


async def test_plugin_vraagt_recente_2fa(authed):
    from .test_buitenaf import _stale
    await _stale(authed)
    assert (await authed.put("/api/plugins/huisstijl", json={"aan": False})).status_code == 403


async def test_kijker_leest_maar_wijzigt_niet(authed):
    from .test_alleen_lezen import _kijker
    c, _ = await _kijker(authed)
    try:
        assert (await c.get("/api/huisstijl")).status_code == 200
        assert (await c.put("/api/huisstijl", json={"accent": "#000000"})).status_code == 403
        assert (await c.post("/api/huisstijl/logo", content=PNG)).status_code == 403
        assert (await c.put("/api/plugins/huisstijl", json={"aan": False})).status_code == 403
    finally:
        await c.aclose()


def test_lijst_van_plugins():
    assert set(plugins.PLUGINS) >= {"huisstijl", "loginscherm", "widgets"}


async def test_kijker_ziet_welke_plugins_aan_staan():
    from app import viewer
    assert viewer.allowed("GET", "/api/plugins")
    assert not viewer.allowed("PUT", "/api/plugins/livestatus")


async def test_plugins_experimental_label(authed):
    """Jonas 14/12: plugins die nog niet stabiel zijn, krijgen het label Experimental."""
    from app import plugins
    lst = {p["key"]: p for p in (await authed.get("/api/plugins")).json()}
    assert lst["cveradar"]["experimental"] is True and lst["huisstijl"]["experimental"] is False
    assert plugins.EXPERIMENTAL.issubset(plugins.PLUGINS)
