"""Alleen-lezen account (verbeterplan ronde 3, stap 4): voor huisgenoten die willen zien of Plex of Home Assistant
werkt, zonder acties, terminal of instellingen.

Een kijker (User.role == "kijker") mag alleen wat hieronder staat: de pagina's en tegels, hun status en hun
geschiedenis, en zijn eigen wachtwoord en sessies. Alles anders geeft 403, ook wat later bijkomt: de lijst is wat mag,
niet wat niet mag. deps.current_user past ze toe op elk verzoek met een sessie.

De tegels krijgt een kijker zonder hun instellingen (adressen van API's, headers, notities): alleen naam, url,
icoon en het soort check.
"""

import re

ADMIN = "admin"
KIJKER = "kijker"
ROLES = (ADMIN, KIJKER)

# (methode, pad): wat een kijker mag. Paden zonder /api-voorvoegsel worden niet aanvaard.
ALLOWED = [
    ("GET", re.compile(r"^/api/layout$")),
    ("GET", re.compile(r"^/api/overzicht$")),
    ("GET", re.compile(r"^/api/services/\d+/history$")),
    ("GET", re.compile(r"^/api/version$")),
    # Dezelfde achtergrond en hetzelfde thema als de beheerder.
    ("GET", re.compile(r"^/api/achtergrond(/beeld/[0-9a-f]+)?$")),
    ("GET", re.compile(r"^/api/thema$")),
    ("GET", re.compile(r"^/api/klokweer$")),
    # Eigen favorieten (alleen tegels die hij toch al ziet).
    ("GET", re.compile(r"^/api/favorieten$")),
    ("PUT", re.compile(r"^/api/favorieten$")),
    ("POST", re.compile(r"^/api/version/seen$")),
    ("GET", re.compile(r"^/api/auth/sessions$")),
    ("DELETE", re.compile(r"^/api/auth/sessions/[A-Za-z0-9_-]+$")),
    ("POST", re.compile(r"^/api/auth/sessions/revoke-others$")),
    ("POST", re.compile(r"^/api/auth/password$")),
    ("POST", re.compile(r"^/api/auth/reauth$")),
]
# Zonder current_user (inloggen, 2FA instellen, uitloggen, Authentik koppelen) of zonder sessie (webhooks, push).
ALWAYS = re.compile(r"^/api/(auth/(state|setup|login|logout|herstel|password/nieuw|totp/enroll|totp/enable)"
                    r"|auth/oidc(/start|/callback|/link)?|push/.*|hooks/.*|healthz|openbaar/.*)$")
# Delen van /api/overzicht voor een kijker: alleen de status van de tegels.
DELEN = ("status",)
SERVICE_KEYS = ("id", "group_id", "name", "description", "url", "icon", "position", "parent_id", "maintenance_until")

DENIED = "Alleen-lezen account: dit kan alleen een beheerder"


def is_viewer(user) -> bool:
    return getattr(user, "role", ADMIN) == KIJKER


def allowed(method: str, path: str) -> bool:
    return any(m == method and rx.fullmatch(path) for m, rx in ALLOWED)


def guard_allows(method: str, path: str) -> bool:
    """Voor de controle op elk verzoek (deps.viewer_guard): de frontend zelf, de loginweg, en wat allowed() toelaat."""
    return not path.startswith("/api") or bool(ALWAYS.fullmatch(path)) or allowed(method, path)


def service(s: dict) -> dict:
    """Een tegel zoals een kijker hem krijgt: geen instellingen, geheimen of notities."""
    out = {k: s.get(k) for k in SERVICE_KEYS}
    out["type"] = "link"
    check = s.get("check") or {}
    out["check"] = {"type": check.get("type")} if check.get("type") else {}
    if check.get("paused"):
        out["check"]["paused"] = True
    out["config"] = {}
    out["secret_keys"] = []
    return out


def pages(pages: list[dict]) -> list[dict]:
    for p in pages:
        for g in p.get("groups") or []:
            g["services"] = [service(s) for s in g.get("services") or []]
    return pages
