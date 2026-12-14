"""Ronde 13/12 nr. 4: na een herstart vragen ~20 tegels ClusterForge tegelijk op. De integratie bundelt dezelfde vragen,
cachet kort, vraagt hoogstens MAX_PARALLEL tegelijk en wacht bij HTTP 429 Retry-After af."""

import asyncio

import httpx
import pytest

from app.integrations import clusterforge as cf

BASE = "http://192.168.62.153:8080"
TOKEN = "cfa_abcdefghijklmnop0123456789"


def _integ(client, slug="plex"):
    return cf.ClusterForge(BASE, {"app": slug}, {"token": TOKEN}, client)


class Slow:
    def __init__(self, fail429=0, retry_after="0"):
        self.calls = 0
        self.busy = 0
        self.max_busy = 0
        self.fail429 = fail429
        self.retry_after = retry_after

    async def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.busy += 1
        self.max_busy = max(self.max_busy, self.busy)
        try:
            await asyncio.sleep(0.01)
            if self.fail429 > 0:
                self.fail429 -= 1
                return httpx.Response(429, headers={"Retry-After": self.retry_after},
                                      json={"code": "rate_limited", "message": "te veel aanvragen met dit token"})
            slug = req.url.path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"slug": slug, "status": "ok", "status_label": "Gezond", "fields": []})
        finally:
            self.busy -= 1


@pytest.fixture
def cache_aan(monkeypatch):
    monkeypatch.setattr(cf, "CACHE_TTL", 10.0)


async def test_zelfde_vraag_gebundeld_en_gecachet(cache_aan):
    api = Slow()
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        res = await asyncio.gather(*(_integ(c).app() for _ in range(20)))
        assert {r["slug"] for r in res} == {"plex"}
        assert api.calls == 1
        await _integ(c).app()
        assert api.calls == 1  # uit de cache


async def test_hoogstens_enkele_tegelijk(cache_aan):
    api = Slow()
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        await asyncio.gather(*(_integ(c, f"app{i}").app() for i in range(20)))
    assert api.calls == 20
    assert api.max_busy <= cf.MAX_PARALLEL


async def test_429_wacht_en_probeert_opnieuw(cache_aan):
    api = Slow(fail429=1, retry_after="0")
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        assert (await _integ(c).app())["slug"] == "plex"
    assert api.calls == 2


async def test_429_geeft_laatste_goede_antwoord(monkeypatch):
    monkeypatch.setattr(cf, "CACHE_TTL", 0.0)
    api = Slow()
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        await _integ(c).app()
        api.fail429 = 5
        assert (await _integ(c).app())["slug"] == "plex"  # verouderd maar geen rode tegel


async def test_429_zonder_cache_blijft_fout():
    api = Slow(fail429=5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        with pytest.raises(cf.IntegrationError) as e:
            await _integ(c).app()
    assert e.value.status == 429
    assert api.calls == 2


async def test_ander_token_eigen_cache(cache_aan):
    api = Slow()
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        await _integ(c).app()
        await cf.ClusterForge(BASE, {"app": "plex"}, {"token": "cfa_ander000000000000000000"}, c).app()
    assert api.calls == 2


def test_versie_local_weg_en_nodes_uit_cluster():
    t = {"status": "ok", "status_label": "Gezond", "cluster": {"slug": "homepage"},
         "fields": [{"key": "nodes", "label": "Nodes", "value": "1/1"},
                    {"key": "version", "label": "Versie", "value": "local"},
                    {"key": "cpu", "label": "CPU", "value": "18%"}]}
    out = cf.ClusterForge.app_fields(t, {"nodes": "3/3", "nodes_down": []})
    assert [(f["label"], f["value"]) for f in out] == [("Nodes", "3/3"), ("CPU", "18%")]
    assert cf.app_cluster_ref(t) == "homepage"
    # Zonder cluster: het veld van de app zelf
    assert cf.ClusterForge.app_fields(t)[0]["value"] == "1/1"


async def test_app_tegel_vraagt_cluster_voor_nodes():
    def api(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/apps/homepage"):
            return httpx.Response(200, json={"status": "ok", "cluster_slug": "homepage",
                                             "fields": [{"key": "nodes", "label": "Nodes", "value": "1/1"},
                                                        {"key": "version", "label": "Versie", "value": "abc1234"}]})
        assert req.url.path == "/api/dashboard/v1/clusters/homepage"
        return httpx.Response(200, json={"status": "healthy", "nodes": "2/3", "nodes_down": ["hp3"]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        out = await _integ(c, "homepage").summary()
    assert [(f["label"], f["value"], f.get("level")) for f in out] == [("Nodes", "2/3", "err"), ("Versie", "abc1234", None)]


async def test_app_zonder_clusterverwijzing_zoekt_cluster_op_naam():
    """Webcheck 13/12: de CF-tegel toonde "Nodes 1/1" op een cluster van 3 (geen cluster in het app-antwoord)."""
    def api(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/apps/media-platform"):
            return httpx.Response(200, json={"status": "ok", "slug": "media-platform", "name": "Media platform",
                                             "fields": [{"key": "nodes", "label": "Nodes", "value": "1/1"}]})
        assert req.url.path == "/api/dashboard/v1/"
        return httpx.Response(200, json={"clusters": [
            {"slug": "homepage", "name": "Homepage", "nodes": "3/3", "nodes_down": []},
            {"slug": "mediaplatform", "name": "Media Platform", "nodes": "2/3", "nodes_down": ["m3"]}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
        out = await _integ(c, "media-platform").summary()
    assert [(f["value"], f.get("level")) for f in out] == [("2/3", "err")]
    # Twee treffers of geen: het veld van de app blijft
    assert cf.match_cluster({"name": "x"}, "x", [{"slug": "x"}, {"name": "X"}]) is None
    assert cf.match_cluster({}, "plex", [{"slug": "homepage"}]) is None
