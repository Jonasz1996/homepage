"""Ronde 2 nr. 2: elke route zonder login (zonder current_user, current_session of recent_auth) staat bewust op deze
lijst. Een nieuwe open route laat deze test falen: zet hem er alleen bij als hij zonder login veilig is."""

from starlette.routing import Route

from app import deps
from app.main import app

AUTH = {deps.current_user, deps.current_session, deps.recent_auth}

OPEN = {
    # Aanmelden zelf.
    "GET /api/auth/state", "POST /api/auth/setup", "POST /api/auth/login", "POST /api/auth/logout",
    "POST /api/auth/herstel", "GET /api/auth/oidc", "GET /api/auth/oidc/start", "GET /api/auth/oidc/callback",
    # Forward-auth: alleen met het geheim van NPM.
    "POST /api/auth/forward",
    # Leeft het? (Zabbix, de watchdog)
    "GET /api/ping", "GET /api/healthz", "GET /.well-known/security.txt", "GET /api/security.txt",
    # Met een geheim token in het adres.
    "GET /api/push/{token}", "POST /api/push/{token}", "POST /api/hooks/{token}", "GET /api/ssh/files/dl/{token}",
    # Web push: een toestel vernieuwt zijn inschrijving met zijn eigen geheim.
    "PUT /api/webpush/subscriptions/renew",
    # Openbare statuspagina en badges: alleen wat je koos, begrensd per IP.
    "GET /api/openbaar/status", "GET /api/openbaar/status.atom", "GET /api/openbaar/badge/{service_id}.svg",
    "GET /api/openbaar/badge/{service_id}/uptime.svg",
    "GET /api/openbaar/badge/{service_id}/ping.svg",
    "GET /api/openbaar/badge/{service_id}/certificaat.svg",
    # Plugin Loginscherm: alleen logo, naam en kleur, en alleen als de plugin aan staat.
    "GET /api/openbaar/huisstijl", "GET /api/openbaar/huisstijl/logo/{sha}",
    # Meertaligheid: de standaardtaal voor het loginscherm (met een sessie: je eigen taal).
    "GET /api/taal",
    # Websockets controleren de sessie zelf bij het openen.
    "WS /api/ssh/ws/{host_id}", "WS /api/cron/ws/run/{job_id}", "WS /api/cron/ws/tail/{target}",
}


def _walk(d):
    for x in d.dependencies:
        yield x.call
        yield from _walk(x)


def _routes():
    for r in app.router.routes:
        for sub in getattr(getattr(r, "original_router", None), "routes", None) or [r]:
            yield sub


def test_routes_zonder_login_staan_op_de_lijst():
    found = set()
    for r in _routes():
        if not hasattr(r, "dependant") or set(_walk(r.dependant)) & AUTH:
            continue
        for m in (r.methods - {"HEAD"}) if isinstance(r, Route) else {"WS"}:
            found.add(f"{m} {r.path}")
    assert found == OPEN
