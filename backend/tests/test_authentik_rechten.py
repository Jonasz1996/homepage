"""Ronde 13 nr. 8: een token met alleen de versie (geen enkel ander recht) laat de tegel werken; alleen de delen die
het niet mag zien vallen weg (docs/authentik.md, de tabel met rechten)."""
import httpx

from app.integrations.authentik import Authentik


def _handler(req: httpx.Request):
    if req.url.path == "/api/v3/admin/version/":
        return httpx.Response(200, json={"version_current": "2025.10.1", "version_latest": "2025.10.1"})
    return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})


async def test_zonder_rechten_blijft_de_tegel():
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as c:
        a = Authentik("https://auth.example", {}, {"token": "t"}, c)
        assert await a.outposts() == []
        assert (await a.health())["version"] == "2025.10.1"
        assert [f["label"] for f in await a.summary()] == ["versie"]
        d = await a.detail()
    # Geen tabellen met logins, certificaten of applicaties; de outposts staan er leeg.
    assert [s.get("title") for s in d["sections"]] == ["Authentik", "outposts"]
