"""Inloggen met Authentik (OpenID Connect). Instellingen staan in de database, aan te passen in het dashboard.

Een login via Authentik geldt alleen voor de gebruiker die dat Authentik-account zelf gekoppeld heeft (⚿ → authentik,
ingelogd met wachtwoord en 2FA, met een verse bevestiging). Het dashboard herkent het account aan de uitgever en de
vaste ID uit het ID-token (iss en sub), nooit aan de naam: die kan veranderen of bij iemand anders terechtkomen.
"""

import asyncio
import ipaddress
import json
import re
import secrets
import time
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlencode, urlparse

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import nodesleutel, outside, viewer, zonderlogin
from ..config import get_settings
from ..db import get_db
from ..deps import audit, client_ip, current_session, current_user, notify, recent_auth, secure_cookie
from ..models import AppState, Session, User
from ..oidc import OidcError, check_claims, discovery, has_mfa, jwks, pkce_pair, subject_is_name, verify_signature
from ..security import DEVICE_COOKIE, decrypt, device_ok, encrypt, read_device
from .auth import _start_session, first_group_login, new_ip_notice, revoke_group_sessions

router = APIRouter(prefix="/api/auth/oidc", tags=["oidc"])

KEY = "oidc"
STATE_COOKIE = "hp_oidc"
STATE_TTL = 600
# Na een koppeling (gelukt of niet) terug naar ⚿ → authentik.
LINK_TARGET = "/?open=security&tab=sso"
NOT_LINKED = ("Dit Authentik-account is nog niet gekoppeld: log in met wachtwoord en 2FA en koppel het onder "
              "⚿ → authentik")
NO_MFA = ("Authentik meldt geen 2FA voor deze login (amr-claim). Zet 2FA aan in je Authentik-flow, of zet "
          "'Authentik moet 2FA melden' uit.")
SUBJECT_MODE = ("Authentik geeft je gebruikersnaam of e-mailadres door als vaste ID (sub): die kan veranderen of later "
                "bij iemand anders terechtkomen. Zet in Authentik bij de provider 'Subject mode' op 'Based on the "
                "User's hashed ID' en koppel opnieuw.")
_clients: dict[bool, httpx.AsyncClient] = {}


def client(insecure: bool = False) -> httpx.AsyncClient:
    if insecure not in _clients:
        _clients[insecure] = httpx.AsyncClient(verify=not insecure, follow_redirects=False, timeout=8)
    return _clients[insecure]


async def _settings(db: AsyncSession) -> dict:
    st = await db.get(AppState, KEY)
    return dict(st.value) if st else {}


async def _seen_issuer(db: AsyncSession, iss: str) -> None:
    """De issuer die Authentik nu meldt (net nagekeken tegen de discovery) onthouden als hij veranderde sinds het
    opslaan: anders bleef een koppeling bij die issuer in ⚿ → authentik en de checklist "verouderd" tot je de
    instellingen opnieuw opsloeg, ook al werkt inloggen."""
    st = await db.get(AppState, KEY)
    if st is not None and st.value.get("iss") != iss:
        st.value = {**st.value, "iss": iss}


# Van wie geloven we het schema (X-Forwarded-Proto en co.): van de nginx op dezelfde container, en van elke afzender op
# een privé-adres (NPM, een andere reverse proxy op het LAN of ClusterForge, ook zonder onze nginx ertussen). Het schema
# beslist alleen over de eigen redirect-URI en het eigen cookie: een toestel op het LAN dat http voorwendt, benadeelt
# alleen zichzelf. Van een publiek adres niet.
_LOCAL_PROXY = {"127.0.0.1", "::1"}


def _private_peer(peer: str) -> bool:
    try:
        ip = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback


def forwarded_proto(request: Request) -> str | None:
    """Het schema dat de proxy meegeeft: https wint als één van de gebruikelijke headers het zegt (X-Forwarded-Proto,
    Forwarded: proto=, X-Forwarded-Ssl: on, of CF-Visitor van Cloudflare als NPM zelf http kreeg), anders http als
    X-Forwarded-Proto dat zegt, anders None."""
    h = request.headers
    protos = [p.strip().lower() for p in (h.get("x-forwarded-proto") or "").split(",") if p.strip()]
    protos += [m.lower() for m in re.findall(r"proto=\"?(https?)", h.get("forwarded") or "", re.I)]
    if (h.get("x-forwarded-ssl") or "").strip().lower() == "on":
        protos.append("https")
    if re.search(r'"scheme"\s*:\s*"https"', h.get("cf-visitor") or ""):
        protos.append("https")
    if "https" in protos:
        return "https"
    return "http" if "http" in protos else None


def _base_url(request: Request) -> str:
    """Het adres van het dashboard zoals de browser het ziet. Eerst HOMEPAGE_PUBLIC_URL als die ingesteld is. Achter
    NPM is het https, ook als NPM en de container onderling http spreken: dat staat in X-Forwarded-Proto (of CF-Visitor
    als Cloudflare de https doet). Uvicorn neemt X-Forwarded-Proto al over met --proxy-headers van 127.0.0.1; draait de
    API anders (een andere service-unit, NPM rechtstreeks naar de API), dan nemen we het hier over van een afzender op
    een privé-adres."""
    public = get_settings().public_url.strip().rstrip("/")
    if public.startswith(("https://", "http://")):
        return public + "/"
    base = str(request.base_url)
    peer = request.client.host if request.client else ""
    proto = forwarded_proto(request) if (peer in _LOCAL_PROXY or _private_peer(peer)) else None
    if proto and not base.startswith(proto + "://"):
        base = proto + base[base.index("://"):]
    return base


def _redirect_uri(request: Request, cfg: dict) -> str:
    base = (cfg.get("redirect_base") or _base_url(request)).rstrip("/")
    return base + "/api/auth/oidc/callback"


def _enabled(cfg: dict) -> bool:
    return bool(cfg.get("enabled") and cfg.get("issuer") and cfg.get("client_id"))


# Het afmeldadres van de outpost van Authentik, op dezelfde host als het dashboard (NPM stuurt /outpost.goauthentik.io/
# naar de outpost, zoals het blok van Authentik voor nginx dat doet).
OUTPOST_SIGN_OUT = "/outpost.goauthentik.io/sign_out"


async def authentik_logout(db: AsyncSession, method: str | None) -> str | None:
    """Waar de browser na afmelden heen moet om ook de sessie bij Authentik te beëindigen (ronde 1 nr. 5), anders ben
    je via Authentik meteen terug binnen. Via OIDC: het end_session_endpoint uit de discovery. Via forward-auth: het
    afmeldadres van de outpost. Met wachtwoord of onbekend: None."""
    if method == "forward":
        return OUTPOST_SIGN_OUT
    if method != "authentik":
        return None
    cfg = await _settings(db)
    if not _enabled(cfg):
        return None
    try:
        disc = await discovery(client(bool(cfg.get("insecure"))), cfg["issuer"])
    except (OidcError, httpx.HTTPError):
        return None
    url = disc.get("end_session_endpoint")
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else None


def _name(cfg: dict, claims: dict) -> str:
    """De naam bij Authentik, alleen om te tonen (auditlog, ⚿ → authentik): herkennen gebeurt op de sub."""
    return str(claims.get(cfg.get("username_claim") or "preferred_username") or "")[:64]


# Ronde 28 nr. 1 (SSO-principe): ligt Authentik plat, dan stuurt het loginscherm je er niet heen maar toont het meteen
# je eigen login. Hoogstens om de 30 s een poging per issuer, en kort (2 s): het loginscherm mag niet blijven hangen.
PLAT_TTL = 30
PLAT_TIMEOUT = 2.0
_plat: dict[str, float] = {}


async def bereikbaar(cfg: dict) -> bool:
    """Antwoordt de discovery van Authentik? Een geslaagde discovery blijft in de cache van oidc.py (DISCOVERY_TTL),
    een mislukte PLAT_TTL seconden hier: zo doet een loginscherm hoogstens één verzoek per 30 s naar buiten."""
    issuer = str(cfg.get("issuer") or "")
    now = time.monotonic()
    if _plat.get(issuer, 0.0) > now:
        return False
    try:
        await asyncio.wait_for(discovery(client(bool(cfg.get("insecure"))), issuer), PLAT_TIMEOUT)
    except (OidcError, TimeoutError, httpx.HTTPError):
        _plat[issuer] = now + PLAT_TTL
        return False
    _plat.pop(issuer, None)
    return True


@router.get("")
async def public_config(request: Request, db: AsyncSession = Depends(get_db)):
    """Voor het loginscherm: staat de knop aan, met welk opschrift, en komt dit bezoek van buitenaf. Van buitenaf is
    Authentik de gewone weg (het loginscherm stuurt je er meteen heen) en je eigen login de noodweg."""
    from . import forwardauth

    cfg = await _settings(db)
    on = _enabled(cfg)
    buiten = bool((await outside.where(request, db))["outside"])
    # Thuis ook aanmelden (⚿ → aanmelden "altijd"): dan is Authentik ook thuis de gewone weg.
    altijd = (await zonderlogin.settings(db))["mode"] == "uit"
    voorkeur = on and (buiten or altijd)
    # Authentik plat: niet doorsturen (je kwam anders op een foutpagina), wel zeggen waarom.
    plat = voorkeur and not await bereikbaar(cfg)
    return {"enabled": on, "label": cfg.get("label") or "Authentik", "buiten": buiten,
            "voorkeur": voorkeur and not plat, "plat": plat,
            # Forward-auth via NPM: het loginscherm probeert eerst dat (routers/forwardauth.py).
            "forward": forwardauth.enabled(await forwardauth._settings(db))}


class SettingsIn(BaseModel):
    enabled: bool = False
    issuer: str = Field(default="", max_length=300)
    client_id: str = Field(default="", max_length=200)
    # None = ongewijzigd, "" = wissen.
    client_secret: str | None = Field(default=None, max_length=500)
    label: str = Field(default="Authentik", max_length=40)
    require_mfa: bool = True
    username_claim: str = Field(default="preferred_username", pattern=r"^[A-Za-z0-9_.-]{1,40}$")
    insecure: bool = False
    redirect_base: str = Field(default="", max_length=300)
    # Groep bij Authentik (claim "groups" in het ID-token) → account hier, voor wie geen gekoppeld account heeft
    # (ronde 2 nr. 5, zoals bij forward-auth).
    groups: dict[str, str] = Field(default_factory=dict, max_length=20)
    # Uit welke claim de groepen komen (ronde 4 nr. 4): Authentik "groups", andere providers soms "roles", Keycloak
    # "realm_access.roles" (een punt gaat een niveau dieper).
    groups_claim: str = Field(default="groups", pattern=r"^[A-Za-z0-9_.:-]{0,80}$")  # leeg = groups

    @field_validator("issuer", "redirect_base")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        if v and not v.lower().startswith(("https://", "http://")):
            raise ValueError("Moet met https:// beginnen")
        return v


@router.get("/settings")
async def read_settings(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    # Gekoppeld bij een andere issuer dan die van nu (bv. na een andere slug of hostnaam): inloggen zoekt op de
    # issuer die Authentik nu meldt, dus die koppeling werkt niet meer.
    stale = bool(user.oidc_sub and cfg.get("iss") and user.oidc_issuer != cfg["iss"])
    return {"enabled": bool(cfg.get("enabled")), "issuer": cfg.get("issuer", ""), "client_id": cfg.get("client_id", ""),
            "has_secret": bool(cfg.get("client_secret")), "label": cfg.get("label") or "Authentik",
            "require_mfa": cfg.get("require_mfa", True), "username_claim": cfg.get("username_claim") or "preferred_username",
            "insecure": bool(cfg.get("insecure")), "redirect_base": cfg.get("redirect_base", ""),
            "groups": cfg.get("groups") or {}, "groups_claim": cfg.get("groups_claim") or "groups", "last": cfg.get("last"), "redirect_uri": _redirect_uri(request, cfg),
            # Het gekoppelde Authentik-account van deze gebruiker (de sub zelf gaat niet naar de browser).
            "linked": bool(user.oidc_sub) and not stale, "link_stale": stale, "linked_name": user.oidc_name or "",
            "linked_issuer": user.oidc_issuer or "",
            # Ronde 32 nr. 4: de laatste dagelijkse controle van het client secret (de worker), of None.
            "secret_check": await _last_check(db)}


async def _last_check(db: AsyncSession) -> dict | None:
    st = await db.get(AppState, CHECK_STATE_KEY)
    v = st.value if st else None
    return {k: v.get(k) for k in ("at", "secret", "error")} if isinstance(v, dict) else None


@router.put("/settings")
async def put_settings(data: SettingsIn, request: Request, user: User = Depends(recent_auth),
                       sess: Session = Depends(current_session), db: AsyncSession = Depends(get_db)):
    await zonderlogin.need_login_outside(request, db, sess)
    cfg = await _settings(db)
    new = data.model_dump(exclude={"client_secret"})
    new["groups"] = {k.strip()[:100]: v.strip()[:64] for k, v in data.groups.items() if k.strip() and v.strip()}
    new["groups_claim"] = data.groups_claim or "groups"
    new["last"] = cfg.get("last")  # wie het laatst binnenkwam, blijft staan
    known = set((await db.execute(select(func.lower(User.username)))).scalars())
    unknown = sorted({v for v in new["groups"].values() if v.lower() not in known})
    if unknown:
        raise HTTPException(422, f"Onbekend account: {', '.join(unknown)}")
    new["client_secret"] = cfg.get("client_secret")
    if data.client_secret is not None:
        new["client_secret"] = encrypt(data.client_secret) if data.client_secret else None
    # De issuer zoals Authentik hem meldt (die staat in elk ID-token): daaraan ziet read_settings of de koppeling nog
    # klopt. Uit staat er niets te controleren; dezelfde issuer houdt wat er al stond.
    new["iss"] = cfg.get("iss") if data.issuer == cfg.get("issuer") else None
    if data.enabled:
        if not (data.issuer and data.client_id):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vul issuer en client-id in")
        await db.commit()  # geen transactie open terwijl de provider antwoordt
        try:
            disc = await discovery(client(data.insecure), data.issuer, fresh=True)
        except OidcError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Issuer niet bruikbaar: {e}") from e
        new["iss"] = disc.get("issuer") or None
    st = await db.get(AppState, KEY)
    if st:
        st.value = new
    else:
        db.add(AppState(key=KEY, value=new))
    # Een groep die weg is (of naar een ander account wijst): wie daarmee binnenkwam, is meteen afgemeld.
    revoked = await revoke_group_sessions(db, "authentik", cfg.get("groups") or {}, new["groups"])
    await nodesleutel.report(db)
    await audit(db, request, user, "oidc_settings_changed", enabled=data.enabled, issuer=data.issuer,
                **({"sessions_revoked": revoked} if revoked else {}))
    await db.commit()
    return await read_settings(request, user, db)


REDIRECT_OK_KEY = "oidc_redirect_ok"
REDIRECT_KEY = "oidc_redirect"


async def _note_redirect(db: AsyncSession, uri: str) -> None:
    """Ronde 31 nr. 5: begon een login of koppeling met een redirect-URI over http (niet localhost), dan staat dat in
    Aandacht: de browser brengt de code dan onversleuteld terug, en Authentik met een https-URI weigert. Een login
    over https wist het weer. Alleen schrijven als het verandert."""
    host = (urlparse(uri).hostname or "").lower()
    bad = uri.startswith("http://") and host not in ("localhost", "127.0.0.1", "::1")
    st = await db.get(AppState, REDIRECT_KEY)
    if bad and (st is None or st.value.get("uri") != uri):
        value = {"uri": uri, "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
        if st:
            st.value = value
        else:
            db.add(AppState(key=REDIRECT_KEY, value=value))
    elif not bad and st is not None:
        await db.delete(st)
    if not bad:
        # De laatste goede redirect-URI: die gebruikt de dagelijkse controle van het secret (Authentik keurt een
        # onbekende redirect-URI af met invalid_client, net als een fout secret).
        ok = await db.get(AppState, REDIRECT_OK_KEY)
        if ok is None:
            db.add(AppState(key=REDIRECT_OK_KEY, value={"uri": uri}))
        elif ok.value.get("uri") != uri:
            ok.value = {"uri": uri}


async def _authorize(request: Request, db: AsyncSession, cfg: dict, **extra) -> tuple[str, str]:
    """Begin van een login of koppeling: (adres bij Authentik, inhoud van het state-cookie, met extra erin).
    Gooit OidcError als de provider niet bruikbaar is."""
    await _note_redirect(db, _redirect_uri(request, cfg))
    # Geen transactie open laten terwijl de provider antwoordt.
    await db.commit()
    disc = await discovery(client(bool(cfg.get("insecure"))), cfg["issuer"])
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier, challenge = pkce_pair()
    params = {"response_type": "code", "client_id": cfg["client_id"], "redirect_uri": _redirect_uri(request, cfg),
              "scope": "openid profile email", "state": state, "nonce": nonce,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    if extra.get("m") == "link":
        # Koppelen: Authentik vraagt opnieuw wie je bent, zodat niet stil het account gekoppeld wordt waarmee deze browser
        # toevallig bij Authentik ingelogd is (bv. akadmin).
        params["prompt"] = "login"
    cookie = encrypt(json.dumps({"s": state, "n": nonce, "v": verifier, "t": time.time(), **extra}))
    return disc["authorization_endpoint"] + "?" + urlencode(params), cookie


def _state_cookie(request: Request, response: Response, value: str) -> None:
    # Lax: de terugkeer van Authentik is een gewone navigatie, die mag dit cookie meesturen.
    response.set_cookie(STATE_COOKIE, value, max_age=STATE_TTL, httponly=True, secure=secure_cookie(request),
                        samesite="lax", path="/api/auth/oidc")


@router.get("/start")
async def start(request: Request, db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    if not _enabled(cfg):
        return RedirectResponse("/?" + urlencode({"login_error": "Inloggen via Authentik staat uit"}), status_code=303)
    try:
        url, cookie = await _authorize(request, db, cfg)
    except OidcError as e:
        return RedirectResponse("/?" + urlencode({"login_error": str(e)}), status_code=303)
    resp = RedirectResponse(url, status_code=303)
    _state_cookie(request, resp, cookie)
    return resp


@router.post("/test")
async def test_provider(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Controleert nu (zonder cache) of Authentik bereikbaar is: de discovery, de sleutels (JWKS), of er een
    afmeldadres is (ronde 3 nr. 7), of Authentik het client secret aanvaardt, de redirect-URI, en of elke node van het
    cluster het secret kan lezen. Verandert niets aan de instellingen."""
    cfg = await _settings(db)
    if not cfg.get("issuer"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vul eerst de issuer in")
    now = datetime.now(timezone.utc)
    nodes = await nodesleutel.report(db, now)
    await db.commit()  # geen transactie open terwijl de provider antwoordt
    redirect = _redirect_uri(request, cfg)
    out: dict = {"ok": False, "issuer": None, "keys": None, "end_session": False, "same_issuer": None, "error": None,
                 "secret": None, "redirect_uri": redirect, "redirect_https": redirect.startswith("https://"),
                 "node": nodesleutel.node_name(),
                 "nodes": [{"name": h, "key": v.get("key"), "oidc": v.get("oidc"), "at": v.get("at")}
                           for h, v in sorted(nodes.items())],
                 "node_problems": nodesleutel.problems(nodes, now, cfg)}
    http = client(bool(cfg.get("insecure")))
    try:
        disc = await discovery(http, cfg["issuer"], fresh=True)
        out["issuer"] = disc.get("issuer")
        out["same_issuer"] = bool(cfg.get("iss")) and disc.get("issuer") == cfg.get("iss")
        out["end_session"] = bool(disc.get("end_session_endpoint"))
        if not disc.get("jwks_uri"):
            raise OidcError("De discovery heeft geen jwks_uri: kies een signing key bij de provider in Authentik")
        out["keys"] = len(await jwks(http, disc["jwks_uri"], fresh=True))
        if not out["keys"]:
            raise OidcError("Authentik geeft geen sleutels (JWKS): kies een signing key bij de provider")
        out["secret"] = await _check_secret(http, disc, cfg, request)
        if out["secret"] in ("fout", "niet_te_lezen"):
            raise OidcError(SECRET_FOUT[out["secret"]])
        out["ok"] = True
    except OidcError as e:
        out["error"] = str(e)[:300]
    return out


SECRET_FOUT = {
    "fout": "Authentik weigert de client-id of het client secret (invalid_client): kopieer het client secret opnieuw "
            "uit de provider in Authentik en sla op.",
    "niet_te_lezen": "Het opgeslagen client secret is op deze node niet te ontsleutelen (een andere secret.key): "
                     "vul het opnieuw in, of zet op elke node dezelfde secret.key.",
}
# Een code die nooit bestaat: Authentik controleert eerst de client (id en secret) en pas daarna de code.
TEST_CODE = "homepage-test-geen-echte-code"


async def _check_secret(http: httpx.AsyncClient, disc: dict, cfg: dict, request: Request | str) -> str:
    """Het client secret echt nagaan bij Authentik, met een token-uitwisseling met een ongeldige code (ronde SSO nr. 1).
    Klopt de client, dan zegt Authentik invalid_grant (de code); klopt de client-id of het secret niet, invalid_client.
    Geeft "ok", "fout", "niet_te_lezen", "geen" (geen secret: een public client) of "onbekend" (een ander antwoord).
    Er ontstaat zo geen sessie of token."""
    if not cfg.get("client_secret"):
        return "geen"
    try:
        secret = decrypt(cfg["client_secret"])
    except (InvalidToken, ValueError):
        return "niet_te_lezen"
    if not disc.get("token_endpoint"):
        raise OidcError("De discovery heeft geen token_endpoint")
    redirect = request if isinstance(request, str) else _redirect_uri(request, cfg)
    form = {"grant_type": "authorization_code", "code": TEST_CODE, "redirect_uri": redirect,
            "client_id": cfg["client_id"], "code_verifier": secrets.token_urlsafe(48)}
    try:
        r = await http.post(disc["token_endpoint"], data=form, auth=httpx.BasicAuth(cfg["client_id"], secret))
    except httpx.HTTPError as e:
        raise OidcError(f"Token-endpoint niet bereikbaar ({type(e).__name__})") from e
    try:
        err = (r.json() or {}).get("error") if r.status_code >= 400 else None
    except (ValueError, AttributeError):
        err = None
    if err == "invalid_client" or r.status_code == 401:
        return "fout"
    if err in ("invalid_grant", "invalid_request"):
        return "ok"
    return "onbekend"


CHECK_STATE_KEY = "oidc_secret_check"
SECRET_CHECK_EVERY = 24 * 3600
SECRET_RETRY_S = 30


async def daily_secret_check(db: AsyncSession) -> dict | None:
    """Ronde 31 nr. 4: één keer per dag (de worker) Authentik vragen of het client secret nog klopt, zoals de testknop.
    Vernieuwt iemand het secret in Authentik, dan weet je het vóór de volgende login mislukt. Bewaart
    {at, secret, error} in AppState; None als er niets na te gaan is (uit of geen secret)."""
    cfg = await _settings(db)
    await db.commit()
    if not _enabled(cfg) or not cfg.get("client_secret"):
        st = await db.get(AppState, CHECK_STATE_KEY)
        if st:
            await db.delete(st)
            await db.commit()
        return None
    http = client(bool(cfg.get("insecure")))
    out = {"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "secret": None, "error": None}
    # Authentik kijkt ook naar de redirect-URI en zegt invalid_client als die niet in de provider staat, net als bij
    # een fout secret (test 13/12: vals alarm met een verzonnen adres). Dus de URI die echt werkt: de basis-URL uit het
    # venster, HOMEPAGE_PUBLIC_URL, of die van de laatste login via https.
    known = (cfg.get("redirect_base") or get_settings().public_url or "").strip().rstrip("/")
    redirect = known + "/api/auth/oidc/callback" if known else ((await db.get(AppState, REDIRECT_OK_KEY)) or
                                                                AppState(value={})).value.get("uri")
    try:
        disc = await discovery(http, cfg["issuer"])
        uri = redirect or "https://homepage.invalid/api/auth/oidc/callback"
        out["secret"] = await _check_secret(http, disc, cfg, uri)
        if out["secret"] == "fout":  # noqa: S105
            # Eén keer opnieuw, even later: een herstartende Authentik of een korte storing is geen fout secret.
            await asyncio.sleep(SECRET_RETRY_S)
            out["secret"] = await _check_secret(http, disc, cfg, uri)
        if out["secret"] == "fout" and not redirect:  # noqa: S105
            # Met een verzonnen redirect-URI kan invalid_client ook over die URI gaan: geen alarm, wel "onbekend".
            out["secret"] = "onbekend"  # noqa: S105 (een uitslag, geen wachtwoord)
    except (OidcError, httpx.HTTPError) as e:
        # Authentik niet bereikbaar: dat meldt de loginpagina al (bereikbaar()); hier geen oordeel over het secret.
        out["error"] = str(e)[:200]
    st = await db.get(AppState, CHECK_STATE_KEY)
    if st:
        st.value = out
    else:
        db.add(AppState(key=CHECK_STATE_KEY, value=out))
    await db.commit()
    return out


@router.post("/link")
async def link(request: Request, response: Response, sess: Session = Depends(current_session),
               user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    """Authentik-account koppelen: een gewone login bij Authentik, maar de terugkeer bewaart het account bij deze
    gebruiker in plaats van in te loggen. Het (versleutelde) state-cookie zegt dat, en bij welke sessie het hoort: het
    sessiecookie is strikt en komt niet mee met de terugkeer van Authentik."""
    cfg = await _settings(db)
    if not _enabled(cfg):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Zet inloggen via Authentik eerst aan en sla op")
    if getattr(sess, "vluchtig", False):
        # De terugkeer van Authentik zoekt deze sessie weer op; zonder login is er geen.
        raise HTTPException(status.HTTP_409_CONFLICT, "Koppelen vraagt een echte login: meld je eerst aan met je eigen "
                            "wachtwoord en 2FA (knop 'aanmelden om te koppelen' hieronder) en koppel dan")
    await zonderlogin.need_login_outside(request, db, sess)
    try:
        url, cookie = await _authorize(request, db, cfg, m="link", u=user.id, sid=sess.id)
    except OidcError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Authentik niet bruikbaar: {e}") from e
    _state_cookie(request, response, cookie)
    return {"url": url}


@router.delete("/link")
async def unlink(request: Request, user: User = Depends(recent_auth), sess: Session = Depends(current_session),
                 db: AsyncSession = Depends(get_db)):
    await zonderlogin.need_login_outside(request, db, sess)
    if user.oidc_sub:
        # Ronde 29 nr. 1: wie ontkoppelt, verwacht dat een login via dat Authentik-account meteen ophoudt. De sessies
        # die via de koppeling binnenkwamen (methode authentik, geen groep) gaan weg; deze sessie blijft altijd.
        rows = (await db.execute(select(Session).where(Session.user_id == user.id, Session.method == "authentik",
                                                       Session.via_group.is_(None), Session.id != sess.id))).scalars()
        weg = 0
        for s in rows:
            await db.delete(s)
            weg += 1
        await audit(db, request, user, "oidc_unlinked", name=user.oidc_name, sub=user.oidc_sub[:64], afgemeld=weg)
        user.oidc_issuer = user.oidc_sub = user.oidc_name = None
        await db.commit()
    return await read_settings(request, user, db)


def _done(target: str) -> HTMLResponse:
    # Via een eigen pagina doorsturen: zo is de volgende navigatie "same-site" en stuurt de browser
    # het (strikte) sessiecookie meteen mee.
    t = escape(target, quote=True)
    # (Een meta-refresh; inline scripts mogen niet van de Content-Security-Policy.)
    resp = HTMLResponse(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={t}">'
                        f'<a href="{t}">verder</a>')
    resp.delete_cookie(STATE_COOKIE, path="/api/auth/oidc")
    return resp


def _linking(saved: dict | None) -> bool:
    return bool(saved and saved.get("m") == "link")


async def _waar(db: AsyncSession, reason: str) -> str:
    """Ronde 32 nr. 6: met meer nodes zegt een technische fout (token, secret, handtekening) op welke node het misliep:
    vaak ligt het aan één node (een andere secret.key, een oude versie). Met één node niets extra."""
    st = await db.get(AppState, nodesleutel.KEY)
    now = datetime.now(timezone.utc)
    live = [h for h, v in (st.value if st else {}).items()
            if isinstance(v, dict) and nodesleutel._recent(v.get("at"), now, nodesleutel.LEVEND)]
    return f"{reason} (op node {nodesleutel.node_name()})" if len(live) > 1 else reason


def _back(saved: dict | None, reason: str, login_page: bool = False) -> HTMLResponse:
    """Terug met de fout: naar het loginscherm, of bij een koppeling naar ⚿ → authentik."""
    if _linking(saved) and not login_page:
        return _done(LINK_TARGET + "&" + urlencode({"oidc_error": reason}))
    return _done("/?" + urlencode({"login_error": reason}))


async def _fail(db: AsyncSession, request: Request, saved: dict | None, reason: str, user: User | None = None,
                login_page: bool = False, **detail) -> HTMLResponse:
    if _linking(saved):
        if user is None and isinstance(saved.get("u"), int):
            user = await db.get(User, saved["u"])
        await audit(db, request, user, "oidc_link_failed", reason=reason, **detail)
    else:
        await audit(db, request, user, "login_failed_oidc", reason=reason, **detail)
    await db.commit()
    return _back(saved, reason, login_page)


@router.get("/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None,
                   db: AsyncSession = Depends(get_db)):
    cfg = await _settings(db)
    # Geen transactie open laten terwijl de provider antwoordt.
    await db.commit()
    try:
        saved = json.loads(decrypt(request.cookies.get(STATE_COOKIE) or ""))
    except Exception:  # noqa: BLE001 - een kapot, oud of vervalst cookie: dan geen state
        saved = None
    if not isinstance(saved, dict):
        saved = None
    valid = bool(saved and state and secrets.compare_digest(saved.get("s", ""), state)
                 and time.time() - saved.get("t", 0) <= STATE_TTL)
    # Zonder geldig state-cookie kwam het verzoek niet van een login die hier begon: niet in de auditlog,
    # anders kan iedereen die vol schrijven.
    if error:
        reason = f"Authentik weigerde: {error[:80]}"
        return await _fail(db, request, saved, reason) if valid else _back(saved, reason)
    if not valid:
        return _back(saved, f"{'Koppelen' if _linking(saved) else 'Login'} verlopen of ongeldig, probeer opnieuw")
    if not _enabled(cfg) or not code:
        return await _fail(db, request, saved, "Inloggen via Authentik staat uit")
    http = client(bool(cfg.get("insecure")))
    try:
        secret = decrypt(cfg["client_secret"]) if cfg.get("client_secret") else None
    except (InvalidToken, ValueError):
        # Een andere secret.key op deze node: zeggen wat er is, geen 500.
        return await _fail(db, request, saved, await _waar(db, SECRET_FOUT["niet_te_lezen"]))
    try:
        disc = await discovery(http, cfg["issuer"])
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(request, cfg),
                "client_id": cfg["client_id"], "code_verifier": saved["v"]}
        try:
            r = await http.post(disc["token_endpoint"], data=form,
                                auth=httpx.BasicAuth(cfg["client_id"], secret) if secret else None)
        except httpx.HTTPError as e:
            raise OidcError(f"Token ophalen mislukt ({type(e).__name__})") from e
        if r.status_code != 200:
            raise OidcError(f"Token ophalen mislukt (HTTP {r.status_code})")
        try:
            body = r.json()
        except ValueError as e:
            # Bv. een HTML-pagina van een proxy ertussen.
            raise OidcError("Token-antwoord van de provider is geen JSON") from e
        if not isinstance(body, dict):
            raise OidcError("Token-antwoord van de provider is geen JSON-object")
        id_token = body.get("id_token")
        if not id_token or not isinstance(id_token, str):
            raise OidcError("Geen ID-token ontvangen")
        keys = await jwks(http, disc["jwks_uri"]) if disc.get("jwks_uri") else []
        try:
            _, claims = verify_signature(id_token, keys, secret)
        except OidcError:
            if not disc.get("jwks_uri"):
                raise
            # Misschien heeft de provider nieuwe sleutels: één keer opnieuw ophalen.
            _, claims = verify_signature(id_token, await jwks(http, disc["jwks_uri"], fresh=True), secret)
        check_claims(claims, disc["issuer"], cfg["client_id"], saved["n"])
    except OidcError as e:
        return await _fail(db, request, saved, await _waar(db, str(e)))
    if _linking(saved):
        return await _link(db, request, cfg, saved, claims)

    # Alleen het gekoppelde account (uitgever en vaste ID), nooit op naam: die kan van iemand anders zijn.
    iss, sub, name = claims["iss"], claims["sub"], _name(cfg, claims)
    user = (await db.execute(select(User).where(User.oidc_sub == sub, User.oidc_issuer == iss))).scalar_one_or_none()
    group = None
    if user is None:
        user, group = await _by_group(db, cfg, claims)
    if user is None:
        return await _fail(db, request, saved, NOT_LINKED, username=name, sub=sub[:64])
    # Een kijker via een groep kan niets veranderen: de login bij Authentik volstaat. Een beheerder heeft 2FA nodig.
    if not (user.totp_enabled or (group and viewer.is_viewer(user))):
        return await _fail(db, request, saved, "Dit account heeft nog geen 2FA in het dashboard", user,
                           **({"group": group} if group else {}))
    if cfg.get("require_mfa", True) and not has_mfa(claims):
        return await _fail(db, request, saved, NO_MFA, user)

    if group is None:
        user.oidc_name = name or user.oidc_name
    await _seen_issuer(db, iss)
    new_ip_notice(db, request, user, known=device_ok(read_device(request.cookies.get(DEVICE_COOKIE)), user),
                  via=" via Authentik")
    await first_group_login(db, request, user, group, name, via=" via Authentik")
    user.last_login_at = datetime.now(timezone.utc)
    user.last_login_ip = client_ip(request) or "?"
    resp = _done("/")
    await _start_session(db, request, resp, user, mfa_ok=True, fresh=False, method="authentik", group=group)
    # Zoals bij forward-auth: wie het laatst via Authentik binnenkwam (ronde 3 nr. 7), voor ⚿ → authentik.
    st = await db.get(AppState, KEY)
    if st is not None:
        st.value = {**(st.value or {}), "last": {"at": user.last_login_at.isoformat(), "name": name,
                                                 "user": user.username, "group": group}}
    await audit(db, request, user, "login", method="oidc", amr=claims.get("amr"),
                **({"group": group, "authentik": name} if group else {}))
    await db.commit()
    return resp


def groups_of(claims: dict, claim: str = "groups") -> set[str]:
    """De groepen uit het ID-token (Authentik zet ze in de claim "groups" van de scope profile). Een andere claim kan:
    "roles", of met punten dieper, zoals "realm_access.roles"."""
    g = claims.get(claim)  # een claim met een punt in de naam zelf gaat voor
    if g is None:
        g = claims
        for part in claim.split("."):
            g = g.get(part) if isinstance(g, dict) else None
    g = g or []
    return {str(x).strip().lower() for x in (g if isinstance(g, list) else [g]) if str(x).strip()}


async def _by_group(db: AsyncSession, cfg: dict, claims: dict) -> tuple[User | None, str | None]:
    """Het account van de eerste groep uit de instellingen waarin Authentik je zet, en die groep."""
    groups = groups_of(claims, cfg.get("groups_claim") or "groups")
    for group, account in (cfg.get("groups") or {}).items():
        if group.lower() in groups:
            user = (await db.execute(select(User).where(func.lower(User.username) == account.lower()))).scalars().first()
            return user, group
    return None, None


async def _link(db: AsyncSession, request: Request, cfg: dict, saved: dict, claims: dict) -> HTMLResponse:
    """Terugkeer van een koppeling: het Authentik-account bewaren bij de gebruiker die ze startte, als die sessie nog
    bestaat en volledig ingelogd is (wachtwoord en 2FA). Er komt geen nieuwe sessie bij."""
    sess = await db.get(Session, str(saved.get("sid") or ""))
    user = sess.user if sess else None
    alive = sess is not None and sess.expires_at.replace(tzinfo=sess.expires_at.tzinfo or timezone.utc) \
        > datetime.now(timezone.utc)
    if not (alive and sess.user_id == saved.get("u") and sess.mfa_ok and user.totp_enabled):
        # Niet (meer) ingelogd: de fout hoort op het loginscherm.
        return await _fail(db, request, saved, "Koppelen mislukt: je bent intussen afgemeld. Log opnieuw in en "
                                               "probeer het nog eens.", login_page=True)
    if cfg.get("require_mfa", True) and not has_mfa(claims):
        return await _fail(db, request, saved, NO_MFA, user)
    iss, sub, name = claims["iss"], claims["sub"], _name(cfg, claims)
    if subject_is_name(claims, cfg.get("username_claim") or "preferred_username"):
        return await _fail(db, request, saved, SUBJECT_MODE, user, sub=sub[:64])
    other = (await db.execute(select(User).where(User.oidc_sub == sub, User.id != user.id))).scalar_one_or_none()
    if other is not None:
        return await _fail(db, request, saved, f"Dit Authentik-account is al gekoppeld aan {other.username}", user)
    uid = user.id
    user.oidc_issuer, user.oidc_sub, user.oidc_name = iss, sub, name or None
    await _seen_issuer(db, iss)
    await audit(db, request, user, "oidc_linked", name=name, sub=sub[:64], issuer=iss)
    notify(db, "Authentik-account gekoppeld",
           f"{user.username} kan nu ook inloggen via Authentik, als {name or 'een account zonder naam'}. Was jij dit "
           "niet? Ontkoppel het onder ⚿ → authentik en wijzig je wachtwoord.", level="warn", source="auth")
    try:
        await db.commit()
    except IntegrityError:
        # Net tegelijk door een andere gebruiker gekoppeld.
        await db.rollback()
        return await _fail(db, request, saved, "Dit Authentik-account is al aan een andere gebruiker gekoppeld",
                           await db.get(User, uid))
    return _done(LINK_TARGET)
