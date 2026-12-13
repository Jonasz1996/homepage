"""Eerlijkere gezondheid: doorverwijzing naar een andere host is down, zelfondertekend op een privé-IP is gezond met
een label, en een app die weg is in ClusterForge wordt eerst getest ("bron kwijt" in plaats van archief)."""

import httpx
from sqlalchemy import select

from app.models import Group, Service, ServiceState
from app.monitoring import clusterforge
from app.monitoring.checks import SELF_SIGNED, HttpClients, Outcome, check_http, run_check, self_signed_ok
from app.monitoring.engine import record
from app.monitoring.routes import Table

from .test_clusterforge_apps import Fake, _services, _setup, layout, tile

SSL_SELF = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate (_ssl.c:1000)"
SSL_EXPIRED = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired (_ssl.c:1000)"


def _redirects(req: httpx.Request) -> httpx.Response:
    if req.url.host == "app.lan" and req.url.path == "/login":
        return httpx.Response(302, headers={"Location": "https://auth.lan/flow"})
    if req.url.host == "app.lan" and req.url.path == "/www":
        return httpx.Response(301, headers={"Location": "https://www.app.lan/"})
    return httpx.Response(200, text="ok")


async def test_doorverwijzing_naar_andere_host_is_down():
    async with httpx.AsyncClient(transport=httpx.MockTransport(_redirects), follow_redirects=True) as c:
        out = await check_http("https://app.lan/login", {}, c)
        assert not out.ok and out.error == "Doorverwezen naar auth.lan (loginpagina?)" and out.redirected_to == "auth.lan"
        # Zelf zo ingesteld: gezond, maar onthouden waarheen.
        out = await check_http("https://app.lan/login", {"redirect_ok": True}, c)
        assert out.ok and out.redirected_to == "auth.lan"
        # www.app.lan is dezelfde host.
        assert (await check_http("https://app.lan/www", {}, c)).ok
        # Niet volgen: een 302 naar elders is down, tenzij je bewust de doorverwijzing test (eigen regel met 3xx).
        assert not (await check_http("https://app.lan/login", {"follow_redirects": False}, c)).ok
        out = await check_http("https://app.lan/login", {"follow_redirects": False, "accept": "302"}, c)
        assert out.ok and out.status_code == 302


class _TwoClients(HttpClients):
    """Met certificaatcontrole faalt de handshake (zoals bij een zelfondertekend certificaat), zonder lukt het."""

    def __init__(self, ssl_error: str):
        super().__init__()
        self.ssl_error = ssl_error

    def get(self, insecure: bool) -> httpx.AsyncClient:
        if insecure not in self._clients:
            def handler(req: httpx.Request) -> httpx.Response:
                if not insecure and req.url.scheme == "https":
                    raise httpx.ConnectError(self.ssl_error, request=req)
                return httpx.Response(200, text="Proxmox")
            self._clients[insecure] = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
        return self._clients[insecure]


async def test_zelfondertekend_op_prive_ip_is_gezond_met_label():
    http = _TwoClients(SSL_SELF)
    out = await run_check({"type": "http"}, "https://192.168.40.50:8006", http)
    assert out.ok and out.note == SELF_SIGNED
    # Op een naam hoort een echt certificaat: blijft down.
    out = await run_check({"type": "http"}, "https://pve.example.com", http)
    assert not out.ok and out.error.startswith("Certificaat niet vertrouwd") and out.note is None
    # Een publiek IP: ook down.
    assert not (await run_check({"type": "http"}, "https://8.8.8.8", http)).ok
    # Zelf insecure gezet: gewoon gezond, zonder label.
    out = await run_check({"type": "http", "insecure": True}, "https://192.168.40.50:8006", http)
    assert out.ok and out.note is None
    await http.aclose()
    # Verlopen blijft down, ook op een privé-IP.
    http = _TwoClients(SSL_EXPIRED)
    out = await run_check({"type": "http"}, "https://192.168.40.50:8006", http)
    assert not out.ok and out.note is None
    await http.aclose()
    assert not self_signed_ok("http://192.168.40.50", "Certificaat niet vertrouwd (x)")


async def test_label_op_de_tegel(authed):
    agen, db, _ = await _setup()
    group = (await db.execute(select(Group))).scalars().first()
    svc = Service(group_id=group.id, name="pve50", type="link", url="https://192.168.40.50:8006", check={"type": "http"})
    db.add(svc)
    await db.flush()
    await record(db, svc, Outcome(True, 4.0, 200, note=SELF_SIGNED))
    await db.commit()
    assert (await db.get(ServiceState, svc.id)).note == SELF_SIGNED
    r = await authed.get("/api/status")
    assert r.status_code == 200 and r.json()[str(svc.id)]["note"] == SELF_SIGNED
    await record(db, svc, Outcome(False, error="Time-out"))
    assert (await db.get(ServiceState, svc.id)).note is None
    await agen.aclose()


async def test_weg_in_clusterforge_maar_leeft_is_bron_kwijt(client):
    agen, db, conn = await _setup()
    fake = Fake()
    http = HttpClients(httpx.MockTransport(fake))
    await clusterforge.run_sync(db, http)
    await db.commit()
    alive = {"https://homepage.example.com"}

    async def probe(url):
        return url in alive

    # Homepage weg in ClusterForge, het adres antwoordt nog: blijft in zijn groep, check loopt, label bron kwijt.
    stats = await clusterforge.apply(db, conn, layout(("Media", tile("plex@plex1", "plex", "Plex"))), [], probe=probe)
    await db.commit()
    s = await _services(db)
    home = s["Homepage"]
    assert stats["kwijt"] == 1 and stats["archived"] == 0
    assert (await db.get(Group, home.group_id)).name == "Infrastructuur"
    assert home.config["cf_kwijt"] and "cf_weg" not in home.config and "paused" not in home.check

    # Antwoordt niet meer: dan toch naar het archief, zonder label.
    alive.clear()
    stats = await clusterforge.apply(db, conn, layout(("Media", tile("plex@plex1", "plex", "Plex"))), [], probe=probe)
    await db.commit()
    home = (await _services(db))["Homepage"]
    assert stats["archived"] == 1 and "cf_kwijt" not in home.config and home.check["paused"] is True
    assert (await db.get(Group, home.group_id)).name == clusterforge.ARCHIVE

    # Stond al in het archief en leeft weer (H20): terug naar zijn groep, check weer aan, bron kwijt.
    alive.add("https://homepage.example.com")
    await clusterforge.apply(db, conn, layout(("Media", tile("plex@plex1", "plex", "Plex"))), [], probe=probe)
    await db.commit()
    home = (await _services(db))["Homepage"]
    assert (await db.get(Group, home.group_id)).name == "Infrastructuur"
    assert home.config["cf_kwijt"] and "cf_weg" not in home.config and "paused" not in home.check

    # Terug in ClusterForge: het label gaat weg.
    await clusterforge.apply(db, conn, layout(
        ("Media", tile("plex@plex1", "plex", "Plex")),
        ("Infrastructuur", tile("homepage@hp", "homepage", "Homepage", "homepage.png", "https://homepage.example.com"))),
        [], probe=probe)
    await db.commit()
    assert "cf_kwijt" not in (await _services(db))["Homepage"].config
    await agen.aclose()


async def test_probe_naam_die_npm_niet_kent_is_weg():
    table = Table({"hosts": {"plex.example.com": {"why": "test"}}})
    http = HttpClients(httpx.MockTransport(lambda r: httpx.Response(200, text="Congratulations")))
    probe = clusterforge.make_probe(http, table)
    # NPM's standaardpagina antwoordt altijd 200: een naam die NPM niet kent telt toch als weg.
    assert not await probe("https://oud.example.com")
    assert await probe("http://192.168.40.27:8096")
    await http.aclose()
