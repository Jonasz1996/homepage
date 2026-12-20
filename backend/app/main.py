import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import i18n, logring
from .proxy import ProxyMiddleware
from .config import apply_timezone, get_settings
from .db import get_db, get_maker
from .deps import COOKIE, csrf_guard, secure_cookie, viewer_guard
from .monitoring import watchdog
from .routers import (apis, attention, auth, backups, bestanden, buitencheck, capacity, configs, cron, diagnose, exposure, heal, health, hooks, importexport, integrations, layout, logs, monitoring, network, notifications,
                      netmap, nieuweservice, noodplan, npmroutes, oidc, outside, overzicht, planning, restoretest, search, securitycheck, ssh, timeline, upgrade, versie,
                      webpush, zabbix)
from .routers import push
from .routers import overupdates, taal
from . import securitytxt
from .routers import bans as bans_router
from .routers import sleutels as sleutels_router
from .routers import certdomein as certdomein_router
from .routers import cveradar as cveradar_router
from .routers import dreiging as dreiging_router
from .routers import ipreputatie as ipreputatie_router
from .routers import wan as wan_router
from .routers import fabrieksreset, favorieten, forwardauth, gebruikers, ntfy as ntfy_router, opruimen, runbooks as runbooks_router, thema, weergave
from .routers import huisstijl, widgets, zoeken
from . import plugins
from .routers import klokweer, statuspagina, zoekmachine
from .routers import clusterforge as clusterforge_router
from .routers import apitokens as apitokens_router
from .routers import crashlog as crashlog_router

log = logging.getLogger("homepage.api")


async def _startup() -> None:
    """Manuele update-runs die liepen toen de API herstartte, als mislukt markeren (anders blijft dat doel geblokkeerd),
    en runs van een nieuwe service als onderbroken (dan kan ongedaan maken)."""
    from .monitoring.upgrade import mark_interrupted
    from .nieuweservice import mark_interrupted as ns_interrupted

    try:
        async with get_maker()() as db:
            n = await mark_interrupted(db, ("manueel",))
            m = await ns_interrupted(db)
            await db.commit()
        # Welke secret.key deze node heeft en of hij het client secret van Authentik kan lezen (meer nodes: Aandacht).
        from . import nodesleutel
        async with get_maker()() as db:
            await nodesleutel.report(db)
            await db.commit()
        if n:
            log.warning("%s update-run(s) onderbroken door herstart", n)
        if m:
            log.warning("%s run(s) van nieuwe service onderbroken door herstart", m)
    except Exception:
        # Opstarten mag hier niet op vastlopen (bv. database nog niet bereikbaar of nog niet gemigreerd).
        log.exception("onderbroken runs markeren mislukt")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # De laatste logregels in het geheugen, voor de diagnose (en homepage.* blijft naar journald gaan).
    logring.install("api")
    apply_timezone()
    await _startup()
    # De API bewaakt de worker (en omgekeerd, zie monitoring/watchdog.py).
    watch = asyncio.create_task(watchdog.api_loop(get_maker())) if get_settings().watchdog else None
    # Eigen logregels en crashes elke minuut in de database (Beheer → Crashlog), zoals worker en syslog.
    flush = asyncio.create_task(logring.flush_loop(get_maker(), "api"))
    yield
    for task in (watch, flush):
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    # Open bestandenvensters: hun SSH-verbindingen sluiten en halve uploads opruimen.
    from . import bestanden as files
    await files.close_all()


app = FastAPI(
    title="homepage",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    dependencies=[Depends(csrf_guard), Depends(viewer_guard)],
    # Tekst van de backend in de taal van het verzoek (app/i18n.py).
    default_response_class=i18n.TaalJSONResponse,
)

# Het echte adres van de bezoeker als de API niet achter de nginx van de container draait (app/proxy.py).
app.add_middleware(ProxyMiddleware)
# De taal van elk verzoek (X-Taal van de frontend, anders de standaardtaal): app/i18n.py.
app.add_middleware(i18n.TaalMiddleware)


@app.exception_handler(StarletteHTTPException)
async def vertaalde_fout(request: Request, exc: StarletteHTTPException):
    """Foutmeldingen in de taal van het verzoek (de tekst in de code is Nederlands)."""
    if isinstance(exc.detail, str):
        exc.detail = i18n.tr(exc.detail)
    elif isinstance(exc.detail, (dict, list)):
        exc.detail = i18n.tr_diep(exc.detail, alles=True)
    return await http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def vertaalde_validatie(request: Request, exc: RequestValidationError):
    """Validatiefouten uit de schema's (ValueError met een Nederlandse tekst) in de taal van het verzoek."""
    if i18n.huidige() != i18n.BRON:
        errors = []
        for e in exc.errors():
            e = dict(e)
            msg = e.get("msg")
            if isinstance(msg, str):
                kop = "Value error, " if msg.startswith("Value error, ") else ""
                e["msg"] = kop + i18n.tr(msg[len(kop):])
            errors.append(e)
        exc = RequestValidationError(errors, body=exc.body)
    return await request_validation_exception_handler(request, exc)


app.include_router(securitytxt.router)
app.include_router(forwardauth.router)
app.include_router(auth.router)
app.include_router(layout.router)
app.include_router(importexport.router)
app.include_router(notifications.router)
app.include_router(monitoring.router)
app.include_router(integrations.router)
app.include_router(ssh.router)
app.include_router(bestanden.router)
app.include_router(logs.router)
app.include_router(capacity.router)
app.include_router(timeline.router)
app.include_router(network.router)
app.include_router(oidc.router)
app.include_router(cron.router)
app.include_router(health.router)
app.include_router(upgrade.router)
app.include_router(heal.router)
app.include_router(configs.router)
app.include_router(hooks.router)
app.include_router(planning.router)
app.include_router(search.router)
app.include_router(restoretest.router)
app.include_router(netmap.router)
app.include_router(apis.router)
app.include_router(zabbix.router)
app.include_router(versie.router)
app.include_router(outside.router)
app.include_router(securitycheck.router)
app.include_router(attention.router)
app.include_router(backups.router)
app.include_router(push.router)
app.include_router(webpush.router)
app.include_router(npmroutes.router)
app.include_router(diagnose.router)
app.include_router(noodplan.router)
app.include_router(overzicht.router)
app.include_router(nieuweservice.router)
app.include_router(buitencheck.router)
app.include_router(exposure.router)
app.include_router(clusterforge_router.router)
app.include_router(weergave.router)
app.include_router(thema.router)
app.include_router(plugins.router)
app.include_router(huisstijl.router)
app.include_router(widgets.router)
app.include_router(zoeken.router)
app.include_router(ntfy_router.router)
app.include_router(wan_router.router)
app.include_router(ipreputatie_router.router)
app.include_router(cveradar_router.router)
app.include_router(dreiging_router.router)
app.include_router(certdomein_router.router)
app.include_router(bans_router.router)
app.include_router(sleutels_router.router)
app.include_router(fabrieksreset.router)
app.include_router(gebruikers.router)
app.include_router(runbooks_router.router)
app.include_router(opruimen.router)
app.include_router(favorieten.router)
app.include_router(statuspagina.router)
app.include_router(klokweer.router)
app.include_router(zoekmachine.router)
app.include_router(apitokens_router.router)
app.include_router(overupdates.router)
app.include_router(taal.router)
app.include_router(crashlog_router.router)


@app.middleware("http")
async def renew_session_cookie(request: Request, call_next):
    response = await call_next(request)
    renew = getattr(request.state, "renew_cookie", None)
    if renew:
        token, lifetime = renew
        response.set_cookie(COOKIE, token, max_age=int(lifetime.total_seconds()), httponly=True,
                            secure=secure_cookie(request), samesite="strict", path="/")
    return response


# Niets van het dashboard hoort in zoekmachines (ronde 5 nr. 7, ronde 6 nr. 10): elk antwoord van de API krijgt
# noindex, ook de openbare (statuspagina, badges, feed). Een badge in een README blijft gewoon zichtbaar: noindex houdt
# alleen zoekmachines tegen. De pagina's zelf krijgen de header van nginx (deploy/nginx.conf); /status alleen niet,
# die zet een meta-tag (StatusPage.svelte), tenzij je indexeren aanzet.
@app.middleware("http")
async def api_noindex(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


# Zonder inloggen: draait de API? (/api/health is het gezondheidsoverzicht in hw en vraagt een login.)
@app.get("/api/ping")
async def ping():
    return {"ok": True}


# Zonder inloggen, alleen thuis: lopen database, worker en checks? Voor een HTTP-item in Zabbix. Geeft niets prijs
# behalve ja of nee.
@app.get("/api/healthz")
async def healthz(request: Request, db: AsyncSession = Depends(get_db)):
    ok = await watchdog.healthz(request, db)
    if ok is None:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    # herstart: deze API draait oudere code dan er op schijf staat (gebouwd zonder herstart, codeversie.py).
    from . import codeversie
    body = {"ok": ok, "herstart": codeversie.api_stale()}
    if not ok:
        # Uitrolbug 13/12: wacht de worker op het slot van de checks (ClusterForge)? Dat apart zeggen, en een verweesd
        # slot vrijgeven (app/werkerslot.py).
        from . import werkerslot
        try:
            slot = await werkerslot.status(db)
            if slot and slot["wacht_s"] >= werkerslot.WAIT_WARN.total_seconds():
                body["worker"] = "wacht op slot"
                body["slot"] = {k: slot[k] for k in ("houder", "wachtend", "wacht_s", "verweesd")}
                body["slot"]["vrijgegeven"] = await werkerslot.release_if_orphaned(db, slot)
        except Exception:
            log.exception("healthz: slot van de checks")
    return JSONResponse(body, status_code=200 if ok else 503)
