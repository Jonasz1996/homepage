"""Ronde 16 nr. 2: accounts zonder tweede factor in het mini dashboard van Authentik."""
import httpx

from app.integrations.authentik import Authentik, device_owner, without_mfa

USERS = [
    {"pk": 1, "username": "akadmin", "is_superuser": True, "is_active": True, "type": "internal"},
    {"pk": 2, "username": "jonas", "is_superuser": True, "is_active": True, "type": "internal"},
    {"pk": 3, "username": "gast", "is_superuser": False, "is_active": True, "type": "external"},
    {"pk": 4, "username": "homepage", "is_superuser": False, "is_active": True, "type": "service_account"},
    {"pk": 5, "username": "bob", "is_superuser": False, "is_active": True, "type": "internal"},
]


def test_zonder_mfa():
    assert device_owner({"user": 2}) == 2 and device_owner({"user": {"pk": 3, "username": "gast"}}) == 3
    assert [u["username"] for u in without_mfa(USERS, {2, 5})] == ["akadmin", "gast"]


def _client(totp=200):
    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/api/v3/admin/version/":
            return httpx.Response(200, json={"version_current": "2025.10.1"})
        if p == "/api/v3/outposts/instances/":
            return httpx.Response(200, json={"results": []})
        if p == "/api/v3/core/users/" and req.url.params.get("page_size") != "1":
            return httpx.Response(200, json={"results": USERS})
        if p == "/api/v3/authenticators/admin/totp/":
            return httpx.Response(totp, json={"results": [{"user": 2}]} if totp == 200 else {"detail": "nee"})
        if p == "/api/v3/authenticators/admin/webauthn/":
            return httpx.Response(200, json={"results": [{"user": {"pk": 3, "username": "gast"}}]})
        if p.startswith("/api/v3/authenticators/admin/"):
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(403, json={"detail": "nee"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_mini_dashboard():
    async with _client() as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    info = {f["label"]: f for f in d["sections"][0]["items"]}
    assert info["zonder 2FA"]["value"] == 2 and info["zonder 2FA"]["level"] == "err"
    rows = {s["title"]: s for s in d["sections"]}["zonder tweede factor"]["rows"]
    assert [(r[0]["v"], r[1]["v"], r[1]["level"]) for r in rows] == [("akadmin", "beheerder", "err"),
                                                                     ("bob", "gebruiker", "warn")]


async def test_zonder_recht():
    async with _client(totp=403) as c:
        d = await Authentik("https://auth.example", {}, {"token": "t"}, c).detail()
    assert "zonder tweede factor" not in {s["title"] for s in d["sections"]}
    assert "zonder 2FA" not in {f["label"] for f in d["sections"][0]["items"]}
