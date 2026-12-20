import hmac
import math
import time
from pathlib import Path
from datetime import date, datetime, time as clock, timedelta, timezone

import pyotp
import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from .. import bestanden, herstel, outside, viewer, zonderlogin
from ..config import get_settings
from ..db import get_db
from ..deps import (COOKIE, GROUP_SESSION, audit, full_login, group_session_days, client_country, client_ip, current_session, current_user, limit_ip, notify,
                    optional_session, recent_auth, secure_cookie)
from ..models import AppState, AuditLog, HerstelVerzoek, Session, User
from ..monitoring import webpush
from ..security import (
    DEVICE_COOKIE,
    DEVICE_DAYS,
    USER_FAILURE_FACTOR,
    check_setup_token,
    decrypt,
    device_ok,
    device_token,
    encrypt,
    hash_password_async,
    limiter,
    new_token,
    password_slot,
    read_device,
    from_session,
    session_device,
    token_id,
    verify_password_async,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

ISSUER = "homepage"


class SetupIn(BaseModel):
    token: str
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=12, max_length=256)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    code: str | None = Field(default=None, max_length=10)


class CodeIn(BaseModel):
    code: str = Field(max_length=10)


class ReauthIn(BaseModel):
    # Alleen de 2FA-code: met het wachtwoord alleen kan het niet meer. Optioneel, zodat een verzoek zonder code een
    # gewone mislukte poging is (401, geteld en in de auditlog) en geen 422.
    code: str | None = Field(default=None, max_length=10)


class PasswordIn(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(min_length=12, max_length=256)


class HerstelIn(BaseModel):
    login: str = Field(min_length=1, max_length=254)


class NewPasswordIn(BaseModel):
    new: str = Field(min_length=12, max_length=256)


# Waar homepage-beheer staat: een gewone installatie zet het in /usr/local/sbin, een node van een homepage-cluster van
# ClusterForge niet (daar rechtstreeks uit de code).
BEHEER_LINK = Path("/usr/local/sbin/homepage-beheer")
BEHEER_SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "beheer.sh"


def herstel_commando() -> str:
    """Het begin van het commando voor accountherstel, zoals de beheerder het als root in de container typt. In Docker
    bestaat deploy/ niet in het image: dan via docker compose, in de map van compose.yaml (de installer: /opt/homepage)."""
    if get_settings().beheerd_door.strip().lower() == "docker":
        return "docker compose exec api python -m app.beheer"
    return "homepage-beheer" if BEHEER_LINK.exists() else f"bash {BEHEER_SCRIPT}"


def temp_expired(user: User) -> bool:
    until = user.password_temp_until
    return until is not None and until.replace(tzinfo=until.tzinfo or timezone.utc) < datetime.now(timezone.utc)


_clock = time.time
# Het toestelcookie van een sessie die al ingelogd is, wordt hoogstens zo vaak vernieuwd (zie state).
DEVICE_REFRESH = 30 * 86400


def _totp_step(user: User, code: str | None) -> int | None:
    """De stap van 30 s (vorige, huidige of volgende) waar de code bij hoort. Een gebruikte stap (of een oudere)
    telt niet, zodat een afgekeken code niet nog eens kan dienen."""
    if not code or not user.totp_secret:
        return None
    totp = pyotp.TOTP(decrypt(user.totp_secret))
    given = code.replace(" ", "").encode()
    now = int(_clock()) // totp.interval
    for step in (now - 1, now, now + 1):
        if step > (user.totp_last_step or -1) and hmac.compare_digest(totp.generate_otp(step).encode(), given):
            return step
    return None


async def _claim_totp(db: AsyncSession, user: User, code: str | None) -> bool:
    """Klopt de code, dan de stap meteen in de database opeisen, voorwaardelijk: van twee verzoeken tegelijk met
    dezelfde code lukt er zo maar één (allebei lazen ze de rij nog vóór de ander bewaarde). De aanroeper bewaart."""
    step = _totp_step(user, code)
    if step is None:
        return False
    r = await db.execute(update(User).where(User.id == user.id, or_(User.totp_last_step.is_(None),
                                                                    User.totp_last_step < step))
                         .values(totp_last_step=step).execution_options(synchronize_session=False))
    if r.rowcount != 1:
        return False
    set_committed_value(user, "totp_last_step", step)
    return True


def _too_many() -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Te veel pogingen, probeer later opnieuw")


def _closed_for_new() -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                         "Te veel foute pogingen voor deze gebruikersnaam: nieuwe toestellen moeten even wachten. "
                         "Op een toestel waarop je al eens inlogde, lukt het wel.")


def _stale_device() -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                         "Je wachtwoord is gewijzigd sinds dit toestel inlogde: het telt nu als nieuw toestel en moet "
                         "even wachten. Op het toestel waarop je het wachtwoord wijzigde, lukt het wel.")


def _busy() -> HTTPException:
    # Telt niet als mislukte poging: er is niets gecontroleerd.
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Even te druk, probeer zo opnieuw")


def _set_device(request: Request, response: Response, user: User, fallback: str | None = None,
                login: bool = False) -> None:
    """Dit toestel onthouden, een jaar lang (bij elke login opnieuw): hier geldt de limiet per gebruikersnaam niet.
    Lax: ook de terugkeer van Authentik (een navigatie van een ander domein) stuurt het mee. fallback: het toestel-ID
    als er nog geen geldig cookie is (anders een nieuw). login: net met 2FA ingelogd (of 2FA aangezet); een ID dat van
    de sessie kwam, wordt dan een eigen: wie die sessie stal, kreeg hetzelfde ID en kon zo de teller van dit toestel
    vullen."""
    dev = read_device(request.cookies.get(DEVICE_COOKIE))
    keep = dev["d"] if device_ok(dev, user) else fallback
    if login and from_session(keep):
        keep = None
    response.set_cookie(
        DEVICE_COOKIE, device_token(user.id, user.username, user.password_hash, keep), max_age=DEVICE_DAYS * 86400,
        httponly=True, secure=secure_cookie(request), samesite="lax", path="/api/auth",
    )


def new_ip_notice(db: AsyncSession, request: Request, user: User, known: bool, via: str = "") -> None:
    """Melding bij een login vanaf een ander IP dan de vorige. Op een bekend toestel ter info, anders een waarschuwing.
    Vóór last_login_ip bijgewerkt wordt."""
    ip = client_ip(request) or "?"
    if user.last_login_ip and user.last_login_ip != ip:
        cc = client_country(request)
        where = f"{ip}{f' ({cc})' if cc else ''}{' (bekend toestel)' if known else ''}"
        notify(db, "Login vanaf nieuw IP", f"{user.username} logde in{via} vanaf {where}.",
               level="info" if known else "warn", source="auth")


GROUP_LOGINS = "groep_logins"


def _seen_at(v) -> str:
    return v.get("at", "") if isinstance(v, dict) else str(v)


async def first_group_login(db: AsyncSession, request: Request, user: User, group: str | None, name: str,
                            via: str) -> None:
    """Melding als iemand voor het eerst via een Authentik-groep binnenkomt (BACKLOG ronde 4 nr. 3): per groep en naam
    bij Authentik, zoals een nieuw toestel. Wie de groep in Authentik krijgt, komt zonder account hier binnen; zo zie
    je het meteen."""
    if not group:
        return
    key = f"{group.lower()}|{(name or '?').lower()}"[:200]
    row = await db.get(AppState, GROUP_LOGINS)
    seen = dict(row.value or {}) if row else {}
    if key in seen:
        return
    ip = client_ip(request) or "?"
    cc = client_country(request)
    notify(db, "Eerste login via een groep",
           f"{name or '?'} kwam voor het eerst binnen{via} via de groep {group} (account {user.username}), "
           f"vanaf {ip}{f' ({cc})' if cc else ''}.", level="warn", source="auth")
    seen[key] = {"at": datetime.now(timezone.utc).isoformat(), "group": group[:100], "name": (name or "?")[:64],
                 "user": user.username, "ip": ip, "via": via.strip()}
    if len(seen) > 500:  # de oudste eerst weg
        seen = dict(sorted(seen.items(), key=lambda kv: _seen_at(kv[1]))[-500:])
    if row is None:
        db.add(AppState(key=GROUP_LOGINS, value=seen))
    else:
        row.value = seen


async def _start_session(db: AsyncSession, request: Request, response: Response, user: User, mfa_ok: bool,
                         fresh: bool = True, method: str = "wachtwoord", group: str | None = None) -> None:
    """fresh=False (inloggen via Authentik): de sessie is aangemeld, maar telt niet als een verse 2FA van het
    dashboard. De eerste gevaarlijke actie (terminal, acties, ...) vraagt dan toch je eigen 2FA-code."""
    s = get_settings()
    token = new_token()
    now = datetime.now(timezone.utc)
    auth_at = now if fresh else now - timedelta(minutes=s.reauth_minutes + 1)
    days = (await group_session_days(db) if group else None) or s.session_days
    db.add(Session(
        id=token_id(token), user_id=user.id, mfa_ok=mfa_ok, created_at=now, auth_at=auth_at,
        expires_at=now + timedelta(days=days), ip=client_ip(request), country=client_country(request),
        last_seen_at=now, user_agent=(request.headers.get("user-agent") or "")[:255], method=method,
        via_group=group[:100] if group else None,
    ))
    response.set_cookie(
        COOKIE, token, max_age=days * 86400, httponly=True,
        secure=secure_cookie(request), samesite="strict", path="/",
    )
    if mfa_ok:
        _set_device(request, response, user, login=True)


async def _user_count(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(User))).scalar_one()


@router.get("/state")
async def state(request: Request, response: Response, db: AsyncSession = Depends(get_db),
                sess: Session | None = Depends(optional_session)):
    user = sess.user if sess else None
    mfa_ok = full_login(sess)
    # Een kijker via Authentik: zijn tijdelijke wachtwoord doet er niet toe (hij meldt aan via Authentik).
    sso_viewer = mfa_ok and not user.totp_enabled
    vluchtig = bool(getattr(sess, "vluchtig", False))
    if mfa_ok and not vluchtig:
        # Al ingelogd met 2FA, dus een bekend toestel: ook als het inlogde voor er toestelcookies waren. En een toestel
        # dat nooit opnieuw hoeft in te loggen (de sessie glijdt mee), houdt zo zijn cookie.
        dev = read_device(request.cookies.get(DEVICE_COOKIE))
        if not device_ok(dev, user) or time.time() - dev["t"] > DEVICE_REFRESH:
            _set_device(request, response, user, fallback=session_device(sess.id))
    return {
        "setup_required": await _user_count(db) == 0,
        "user": {"username": user.username, "totp_enabled": user.totp_enabled,
                 # Na accountherstel: eerst een eigen wachtwoord kiezen, dan 2FA opnieuw.
                 "nieuw_wachtwoord": user.password_temp_until is not None and not sso_viewer,
                 # "kijker": alleen-lezen account (viewer.py), de frontend toont dan alleen de tegels.
                 "role": user.role or "admin"} if user else None,
        "mfa_ok": mfa_ok,
        "site_name": get_settings().site_name,
        # Zonder login (zonderlogin.py): sessie = er is ook een echte login op dit toestel.
        "zonder_login": bool(getattr(sess, "zonder_login", False)),
        "sessie": bool(sess) and not vluchtig,
        # Voor "Kan niet inloggen?" op de inlogpagina: welk commando de beheerder uitvoert (zegt niets over accounts).
        "herstel_commando": herstel_commando(),
    }


@router.post("/setup")
async def setup(data: SetupIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    if await _user_count(db) > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Er bestaat al een account")
    if not check_setup_token(data.token):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Ongeldige setup-code")
    with password_slot() as free:
        if not free:
            raise _busy()
        pw_hash = await hash_password_async(data.password)
    user = User(username=data.username, password_hash=pw_hash)
    db.add(user)
    await db.flush()
    await _start_session(db, request, response, user, mfa_ok=False)
    await audit(db, request, user, "setup")
    await db.commit()
    return {"ok": True}


def _need_own_password(user: User) -> None:
    if user.password_temp_until is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kies eerst een nieuw wachtwoord")


@router.get("/totp/enroll")
async def totp_enroll(sess: Session = Depends(current_session), db: AsyncSession = Depends(get_db)):
    user = sess.user
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "2FA staat al aan")
    _need_own_password(user)
    if not user.totp_secret:
        user.totp_secret = encrypt(pyotp.random_base32())
        await db.commit()
    secret = decrypt(user.totp_secret)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name=ISSUER)
    # Donker op wit: omgekeerde QR-codes worden door veel apps niet gelezen.
    svg = segno.make(uri, error="m").svg_inline(scale=5, dark="#000", light="#fff", border=3)
    return {"secret": secret, "uri": uri, "qr_svg": svg}


@router.post("/totp/enable")
async def totp_enable(data: CodeIn, request: Request, response: Response, sess: Session = Depends(current_session),
                      db: AsyncSession = Depends(get_db)):
    user = sess.user
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "2FA staat al aan")
    _need_own_password(user)
    if not await _claim_totp(db, user, data.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Code klopt niet")
    user.totp_enabled = True
    sess.mfa_ok = True
    sess.auth_at = datetime.now(timezone.utc)
    await audit(db, request, user, "totp_enabled")
    notify(db, "2FA ingeschakeld", f"Voor gebruiker {user.username}.", level="ok", source="auth")
    await db.commit()
    # Het toestel waarop je 2FA aanzette, is meteen bekend, met een eigen ID (niet dat van de sessie, via /state).
    _set_device(request, response, user, login=True)
    return {"ok": True}


def _closed_notice(db: AsyncSession, user: User, key: str, limit: int) -> None:
    """Gaat de teller per gebruikersnaam dicht, dan één melding (ook op de gsm), niet bij elke poging daarna."""
    secs = limiter.newly_locked(key, limit)
    if secs:
        notify(db, "Inloggen dicht voor nieuwe toestellen",
               f"{limit} mislukte pogingen voor {user.username} binnen {get_settings().login_window_minutes} min. "
               f"Nieuwe toestellen kunnen de komende {math.ceil(secs / 60)} min niet inloggen (langer als de pogingen "
               f"doorgaan). Op een toestel waarop je al eens inlogde, lukt het wel.",
               level="warn", source="auth", key="login-dicht")


async def _noodweg(request: Request, db: AsyncSession) -> bool:
    """Van buitenaf met het eigen wachtwoord terwijl inloggen via Authentik aan staat: dat is de noodweg (zonderlogin.py).
    Het mag, maar je krijgt er een melding van."""
    st = await db.get(AppState, "oidc")
    cfg = (st.value or {}) if st else {}
    if not (cfg.get("enabled") and cfg.get("issuer") and cfg.get("client_id")):
        return False
    return bool((await outside.where(request, db))["outside"])


@router.post("/login")
async def login(data: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request) or "?"
    name = data.username.lower()
    # Foute wachtwoorden tellen per IP (streng) en per gebruikersnaam (ruim, zie USER_FAILURE_FACTOR). Op een toestel
    # waarop deze gebruiker al met 2FA inlogde, telt niet de teller per gebruikersnaam (die kan iedereen vullen) maar
    # een strenge per toestel. Foute 2FA-codes na een juist wachtwoord tellen streng per gebruiker, ook op een bekend
    # toestel: wie dat doet, kent het wachtwoord al.
    dev = read_device(request.cookies.get(DEVICE_COOKIE))
    dev = dev if dev and dev["n"] == name else None
    ip_key, user_key, totp_key = f"ip:{limit_ip(request)}", f"user:{name}", f"totp:{name}"
    user_limit = s.login_max_failures * USER_FAILURE_FACTOR
    name_key, name_limit = (f"dev:{dev['d']}", s.login_max_failures) if dev else (user_key, user_limit)
    if limiter.blocked(ip_key, totp_key):
        raise _too_many()
    if limiter.blocked(name_key, limit=name_limit):
        raise _too_many() if dev else _closed_for_new()
    with password_slot(known=dev is not None) as free:
        if not free:
            raise _busy()
        # Nog vóór de eerste await als mislukt tellen: zo zien verzoeken tegelijk elkaars poging, en raken er niet
        # meer door dan de limiet. Klopt het wachtwoord, dan wordt dit teruggedraaid of gewist.
        limiter.fail(ip_key, name_key)
        user = (await db.execute(select(User).where(func.lower(User.username) == name))).scalar_one_or_none()
        if dev and not device_ok(dev, user):
            # Een cookie van vóór een nieuw wachtwoord: toch een onbekend toestel, met de teller per gebruikersnaam.
            limiter.undo(name_key)
            dev, name_key = None, user_key
            if limiter.blocked(user_key, limit=user_limit):
                limiter.undo(ip_key)
                raise _stale_device()
            limiter.fail(user_key)
        pw_hash = user.password_hash if user else None
        # De verbinding terug naar de pool terwijl argon2 rekent (user blijft bruikbaar: expire_on_commit=False).
        await db.commit()
        ok = await verify_password_async(pw_hash, data.password)
    if not ok:
        await audit(db, request, user, "login_failed", username=data.username[:64])
        if user is not None and not dev:
            _closed_notice(db, user, user_key, user_limit)
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Onjuiste gebruikersnaam of wachtwoord")
    if temp_expired(user):
        # Alleen wie het tijdelijke wachtwoord kent, ziet dit. Telt als mislukt: het geeft geen toegang.
        await audit(db, request, user, "login_failed", username=data.username[:64], reden="tijdelijk verlopen")
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Dit tijdelijke wachtwoord is verlopen. Vraag je beheerder om het herstelcommando "
                            "opnieuw uit te voeren.")
    if user.totp_enabled:
        if not data.code:
            # Het wachtwoord klopte: deze tussenstap telt niet als mislukte poging.
            limiter.undo(ip_key, name_key)
            return {"ok": False, "code_required": True}
        # De teller voor 2FA-codes pas na het wachtwoord (een fout wachtwoord met een code erbij mag de 2FA van de
        # eigenaar niet dichtzetten), maar wel zonder await tussen kijken en tellen.
        if limiter.blocked(totp_key):
            limiter.undo(ip_key, name_key)
            raise _too_many()
        limiter.fail(totp_key)
        if not await _claim_totp(db, user, data.code):
            await audit(db, request, user, "login_failed_totp")
            if not dev:
                _closed_notice(db, user, user_key, user_limit)
            from .. import nodesleutel

            hint = await nodesleutel.klok_hint(db)
            await db.commit()
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "2FA-code klopt niet." + hint if hint else "2FA-code klopt niet")
    # Op een bekend toestel blijft de teller per gebruikersnaam staan: die geldt hier niet, en wissen zou ze weer
    # openzetten voor wie ze vulde.
    limiter.reset(ip_key, name_key, totp_key)
    new_ip_notice(db, request, user, known=dev is not None)
    noodweg = await _noodweg(request, db)
    if noodweg:
        notify(db, "Ingelogd via de noodweg",
               f"{user.username} logde van buitenaf in met het eigen wachtwoord en 2FA in plaats van via Authentik "
               f"(vanaf {ip}). Was jij dit niet? Wijzig je wachtwoord en kijk je sessies na onder ⚿.",
               level="warn", source="auth")
    user.last_login_at = datetime.now(timezone.utc)
    user.last_login_ip = ip
    await _start_session(db, request, response, user, mfa_ok=user.totp_enabled)
    await audit(db, request, user, "login", **({"tijdelijk_wachtwoord": True} if user.password_temp_until else {}),
                **({"noodweg": True} if noodweg else {}))
    await db.commit()
    return {"ok": True, "mfa_ok": user.totp_enabled, "nieuw_wachtwoord": user.password_temp_until is not None}


def _confirm_keys(request: Request, sess: Session) -> tuple[str, ...]:
    """Bevestigen (reauth, wachtwoord wijzigen) telt apart van het inloggen, per sessie en per IP. Niet per gebruiker:
    dan kon een gestolen sessie met foute codes het bevestigen op al je andere toestellen dichtzetten. Zonder login
    alleen per IP: die sessie delen alle bezoekers."""
    if getattr(sess, "vluchtig", False):
        return (f"confirm-ip:{limit_ip(request)}",)
    return f"confirm:{sess.id}", f"confirm-ip:{limit_ip(request)}"


@router.post("/reauth")
async def reauth(data: ReauthIn, request: Request, sess: Session = Depends(current_session),
                 user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if getattr(sess, "vluchtig", False):
        return {"ok": True}  # zonder login valt er niets te bevestigen (en geen 2FA-code te raden)
    keys = _confirm_keys(request, sess)
    if limiter.blocked(*keys):
        raise _too_many()
    limiter.fail(*keys)  # vóór de eerste await, zoals bij het inloggen
    if not await _claim_totp(db, user, data.code):
        await audit(db, request, user, "reauth_failed")
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bevestiging mislukt")
    limiter.reset(*keys)
    sess.auth_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True}


@router.post("/password")
async def change_password(data: PasswordIn, request: Request, response: Response,
                          sess: Session = Depends(current_session), user: User = Depends(recent_auth),
                          db: AsyncSession = Depends(get_db)):
    # recent_auth: met alleen een (gestolen) sessie en het wachtwoord kan het niet, er hoort een verse 2FA-code bij.
    # Zonder login van buitenaf niet: anders raadt wie het adres kent hier je wachtwoord, en sluit hij je buiten met
    # een nieuw. Met een echte login van buitenaf: een verse 2FA, ook overal zonder login.
    await zonderlogin.need_login_outside(request, db, sess)
    vluchtig = bool(getattr(sess, "vluchtig", False))
    keys = _confirm_keys(request, sess)
    # Zonder login (thuis) delen alle bezoekers die sessie: per IP, en samen hoogstens zoveel als het inloggen per
    # gebruikersnaam toelaat, zodat ook veel adressen samen niet eindeloos kunnen raden.
    shared = (f"confirm-zonder-login:{user.id}",) if vluchtig else ()
    shared_limit = get_settings().login_max_failures * USER_FAILURE_FACTOR
    if limiter.blocked(*keys) or (shared and limiter.blocked(*shared, limit=shared_limit)):
        raise _too_many()
    # Een ingelogde sessie met verse 2FA is de eigenaar (de plaatsen voor bekende toestellen); zonder login niet.
    with password_slot(known=not vluchtig) as free:
        if not free:
            raise _busy()
        limiter.fail(*keys, *shared)  # vóór de eerste await
        await db.commit()  # geen verbinding vasthouden terwijl argon2 rekent
        ok = await verify_password_async(user.password_hash, data.current)
        new_hash = await hash_password_async(data.new) if ok else None
    if not ok:
        await audit(db, request, user, "password_change_failed")
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Huidig wachtwoord klopt niet")
    limiter.reset(*keys, *shared)
    user.password_hash = new_hash
    # Alle andere sessies afmelden, en de vernieuwgeheimen van de gsm's laten vervallen. Het nieuwe wachtwoord maakt
    # ook alle bekende toestellen weer onbekend (hun cookie hangt aan de hash); dit toestel krijgt hieronder een nieuw.
    await db.execute(delete(Session).where(Session.user_id == user.id, Session.id != sess.id))
    await webpush.forget_renew(db, user.id)
    await audit(db, request, user, "password_changed")
    notify(db, "Wachtwoord gewijzigd", f"Voor {user.username}, vanaf {client_ip(request) or '?'}. Alle andere "
           f"apparaten zijn afgemeld en tellen als nieuw toestel tot ze opnieuw inloggen.", level="warn", source="auth")
    await db.commit()
    # Hun bestandenvensters (en downloads die lopen) ook dicht, zoals bij "alle andere afmelden".
    await bestanden.close_where(lambda f: f.user_id == user.id and f.sess_id != sess.id
                                and not f.sess_id.startswith(zonderlogin.TRANSIENT_PREFIX))
    if not vluchtig:  # zonder login logde dit toestel niet in, zoals in state()
        _set_device(request, response, user)
    return {"ok": True}


@router.post("/herstel")
async def herstel_aanvragen(data: HerstelIn, request: Request, db: AsyncSession = Depends(get_db)):
    """"Kan niet inloggen?": een code voor de beheerder (homepage-beheer herstel <code>). Voor elke login hetzelfde
    antwoord, ook voor een die niet bestaat: zo verraadt dit niet welke accounts er zijn. De login staat in het
    verzoek op de server, niet in de code; de code geldt één keer en herstel.VERZOEK_GELDIG lang."""
    key = f"herstel:{limit_ip(request)}"
    if limiter.blocked(key):
        raise _too_many()
    limiter.fail(key)  # elke aanvraag telt: hoogstens login_max_failures per venster per IP
    login = data.login.strip()
    now = datetime.now(timezone.utc)
    user = (await db.execute(select(User).where(func.lower(User.username) == login.lower()))).scalar_one_or_none()
    # Opruimen: verlopen of gebruikte verzoeken weg, en hoogstens MAX_OPEN openstaande (de oudste gaan eerst).
    await db.execute(delete(HerstelVerzoek).where(or_(HerstelVerzoek.expires_at < now,
                                                      HerstelVerzoek.used_at.is_not(None))))
    ouder = (await db.execute(select(HerstelVerzoek.id).order_by(HerstelVerzoek.id.desc())
                              .offset(herstel.MAX_OPEN - 1))).scalars().all()
    if ouder:
        await db.execute(delete(HerstelVerzoek).where(HerstelVerzoek.id.in_(ouder)))
    code = herstel.nieuwe_code()
    until = now + herstel.VERZOEK_GELDIG
    db.add(HerstelVerzoek(code_hash=herstel.code_hash(code), login=login[:254], user_id=user.id if user else None,
                          created_at=now, expires_at=until, ip=client_ip(request)))
    await audit(db, request, user, "herstel_aangevraagd", login=login[:64])
    await db.commit()
    return {"code": code, "geldig_tot": until, "commando": f"{herstel_commando()} herstel {code}"}


@router.post("/password/nieuw")
async def first_password(data: NewPasswordIn, request: Request, response: Response,
                         sess: Session = Depends(current_session), db: AsyncSession = Depends(get_db)):
    """Na accountherstel (homepage-beheer herstel): ingelogd met het tijdelijke wachtwoord, nog zonder 2FA. Hier kies
    je een eigen wachtwoord; daarna stel je 2FA opnieuw in. Alleen met een echte sessie van die login."""
    user = sess.user
    if getattr(sess, "vluchtig", False) or user.password_temp_until is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Er is geen tijdelijk wachtwoord om te vervangen")
    if temp_expired(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Het tijdelijke wachtwoord is verlopen. Vraag je beheerder om het herstelcommando "
                            "opnieuw uit te voeren.")
    keys = _confirm_keys(request, sess)
    if limiter.blocked(*keys):
        raise _too_many()
    with password_slot(known=False) as free:
        if not free:
            raise _busy()
        limiter.fail(*keys)  # vóór de eerste await
        await db.commit()
        same = await verify_password_async(user.password_hash, data.new)
        new_hash = None if same else await hash_password_async(data.new)
    if same:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kies een ander wachtwoord dan het tijdelijke")
    limiter.reset(*keys)
    user.password_hash = new_hash
    user.password_temp_until = None
    sess.auth_at = datetime.now(timezone.utc)
    await db.execute(delete(Session).where(Session.user_id == user.id, Session.id != sess.id))
    await audit(db, request, user, "password_changed", na_herstel=True)
    notify(db, "Account hersteld", f"{user.username} koos een nieuw wachtwoord na accountherstel, vanaf "
           f"{client_ip(request) or '?'}. Nu nog 2FA opnieuw instellen.", level="warn", source="auth")
    await db.commit()
    return {"ok": True}


@router.post("/logout")
async def logout(request: Request, response: Response, sess: Session | None = Depends(optional_session),
                 db: AsyncSession = Depends(get_db)):
    from .oidc import authentik_logout  # oidc importeert auth

    out: dict = {"ok": True}
    if sess and not getattr(sess, "vluchtig", False):
        if url := await authentik_logout(db, sess.method):
            out["authentik_logout"] = url
        await audit(db, request, sess.user, "logout")
        await db.delete(sess)
        await db.commit()
        # Open bestandenvensters (en downloads die lopen) van deze sessie dicht, zoals de terminal.
        await bestanden.close_where(lambda f: f.sess_id == sess.id)
    request.state.renew_cookie = None
    response.delete_cookie(COOKIE, path="/")
    return out


# --- Sessies en auditlog ----------------------------------------------------------

def _session_out(s: Session, current: str) -> dict:
    return {"id": s.id[:16], "current": s.id == current, "ip": s.ip, "country": s.country,
            "user_agent": s.user_agent, "created_at": s.created_at, "last_seen_at": s.last_seen_at or s.created_at,
            "expires_at": s.expires_at, "mfa_ok": s.mfa_ok, "method": s.method, "via_group": s.via_group}


async def revoke_group_sessions(db: AsyncSession, method: str, old: dict, new: dict) -> int:
    """Trekt de sessies in die via een groep binnenkwamen (OIDC: method "authentik", forward-auth: "forward") als die
    groep niet meer in de lijst staat of nu naar een ander account wijst. Geeft het aantal terug."""
    def norm(m: dict) -> dict:
        return {str(k).strip().lower(): str(v).strip().lower() for k, v in (m or {}).items()}

    before, after = norm(old), norm(new)
    gone = {g for g, acc in before.items() if after.get(g) != acc}
    if not gone:
        return 0
    rows = (await db.execute(select(Session).where(Session.method == method, Session.via_group.is_not(None)))).scalars()
    hit = [s for s in rows if s.via_group.strip().lower() in gone]
    for s in hit:
        await db.delete(s)
    return len(hit)


@router.get("/sessions")
async def list_sessions(sess: Session = Depends(current_session), user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Session).where(Session.user_id == user.id)
                             .order_by(Session.created_at.desc()))).scalars().all()
    out = [_session_out(s, sess.id) for s in rows]
    return sorted(out, key=lambda x: (not x["current"], -x["last_seen_at"].timestamp()))


@router.delete("/sessions/{short_id}")
async def revoke_session(short_id: str, request: Request, sess: Session = Depends(current_session),
                         user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    # Naar buiten toe tonen we alleen de eerste 16 tekens van de sessie-id (zelf al een hash).
    if len(short_id) != 16 or sess.id.startswith(short_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Gebruik afmelden voor je eigen sessie")
    target = (await db.execute(select(Session).where(Session.user_id == user.id,
                                                     Session.id.startswith(short_id, autoescape=True)))).scalars().first()
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sessie niet gevonden")
    await audit(db, request, user, "session_revoked", ip=target.ip, country=target.country)
    gone = target.id
    await db.delete(target)
    await db.commit()
    await bestanden.close_where(lambda f: f.sess_id == gone)
    return {"ok": True}


@router.post("/sessions/revoke-others")
async def revoke_others(request: Request, sess: Session = Depends(current_session),
                        user: User = Depends(recent_auth), db: AsyncSession = Depends(get_db)):
    result = await db.execute(delete(Session).where(Session.user_id == user.id, Session.id != sess.id))
    await webpush.forget_renew(db, user.id)
    await audit(db, request, user, "sessions_revoked", count=result.rowcount)
    await db.commit()
    await bestanden.close_where(lambda f: f.user_id == user.id and f.sess_id != sess.id
                                and not f.sess_id.startswith(zonderlogin.TRANSIENT_PREFIX))
    return {"ok": True, "count": result.rowcount}


async def _audit_query(db: AsyncSession, action: str | None, ip: str | None, wie: str | None,
                       van: date | None = None, tot: date | None = None):
    """Ronde 30 nr. 1: filteren op soort (begin), IP (begin, bv. 192.168.0.) en gebruiker (naam). Een onbekende naam
    geeft niets, niet alles. Ronde 31 nr. 6: van en tot (dagen in de tijdzone van het dashboard, allebei inbegrepen)."""
    from ..config import tzinfo

    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    tz = tzinfo()
    # Een datum aan de rand van de kalender (0001-01-01, 9999-12-31) is geen grens: anders loopt de omrekening over.
    if van and van > date(1970, 1, 1):
        stmt = stmt.where(AuditLog.ts >= datetime.combine(van, clock.min, tz))
    if tot and tot < date(9999, 1, 1):
        stmt = stmt.where(AuditLog.ts < datetime.combine(tot + timedelta(days=1), clock.min, tz))
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action[:64], autoescape=True))
    if ip:
        stmt = stmt.where(AuditLog.ip.startswith(ip.strip()[:64], autoescape=True))
    if wie:
        uid = (await db.execute(select(User.id).where(func.lower(User.username) == wie.strip().lower()[:64]))).scalar()
        stmt = stmt.where(AuditLog.user_id == (uid if uid is not None else -1))
    return stmt


@router.get("/audit")
async def audit_log(before_id: int | None = None, action: str | None = None, limit: int = 100, ip: str | None = None,
                    wie: str | None = None, van: date | None = None, tot: date | None = None,
                    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    limit = max(1, min(limit, 500))
    stmt = (await _audit_query(db, action, ip, wie, van, tot)).limit(limit)
    if before_id is not None:
        stmt = stmt.where(AuditLog.id < before_id)
    rows = (await db.execute(stmt)).scalars().all()
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars()}
    return {"items": [{"id": a.id, "ts": a.ts, "action": a.action, "detail": a.detail, "ip": a.ip,
                       "user": names.get(a.user_id), "node": a.node} for a in rows],
            "more": len(rows) == limit}


# Ronde 32 nr. 5: hoe lang het auditlog bewaard blijft (housekeeping in de worker), instelbaar.
AUDIT_KEEP_KEY = "audit_bewaren"
AUDIT_KEEP_DEFAULT, AUDIT_KEEP_MIN, AUDIT_KEEP_MAX = 365, 30, 3650


async def audit_keep_days(db: AsyncSession) -> int:
    st = await db.get(AppState, AUDIT_KEEP_KEY)
    try:
        days = int((st.value or {}).get("dagen", AUDIT_KEEP_DEFAULT)) if st else AUDIT_KEEP_DEFAULT
    except (TypeError, ValueError):
        days = AUDIT_KEEP_DEFAULT
    return max(AUDIT_KEEP_MIN, min(days, AUDIT_KEEP_MAX))


class KeepIn(BaseModel):
    dagen: int = Field(ge=AUDIT_KEEP_MIN, le=AUDIT_KEEP_MAX)


@router.get("/audit/bewaren")
async def get_audit_keep(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return {"dagen": await audit_keep_days(db), "min": AUDIT_KEEP_MIN, "max": AUDIT_KEEP_MAX}


@router.put("/audit/bewaren")
async def put_audit_keep(body: KeepIn, request: Request, user: User = Depends(recent_auth),
                         db: AsyncSession = Depends(get_db)):
    """Korter bewaren wist bij de volgende opruimbeurt (de worker) de oudere regels: daarom 2FA en in het log."""
    old = await audit_keep_days(db)
    st = await db.get(AppState, AUDIT_KEEP_KEY)
    if st:
        st.value = {"dagen": body.dagen}
    else:
        db.add(AppState(key=AUDIT_KEEP_KEY, value={"dagen": body.dagen}))
    await audit(db, request, user, "audit_bewaren", van=old, naar=body.dagen)
    await db.commit()
    return {"dagen": body.dagen, "min": AUDIT_KEEP_MIN, "max": AUDIT_KEEP_MAX}


AUDIT_CSV_MAX = 10_000


@router.get("/audit.csv")
async def audit_csv(request: Request, action: str | None = None, ip: str | None = None, wie: str | None = None,
                    van: date | None = None, tot: date | None = None,
                    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Ronde 30 nr. 2: het auditlog als CSV, met dezelfde filters, nieuwste eerst, hoogstens AUDIT_CSV_MAX regels.
    Cellen nooit als formule (csv_cell). Het downloaden zelf komt ook in het log."""
    import json as _json

    from fastapi.responses import StreamingResponse

    from ..config import tzinfo
    from .monitoring import csv_cell

    rows = (await db.execute((await _audit_query(db, action, ip, wie, van, tot)).limit(AUDIT_CSV_MAX))).scalars().all()
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars()}
    await audit(db, request, user, "export_auditlog", regels=len(rows),
                **{k: v[:64] for k, v in (("soort", action), ("ip", ip), ("wie", wie)) if v},
                **{k: d.isoformat() for k, d in (("van", van), ("tot", tot)) if d})
    await db.commit()
    tz = tzinfo()

    def lines():
        yield "tijd,wie,wat,ip,details,node\r\n"
        for a in rows:
            ts = a.ts if a.ts.tzinfo else a.ts.replace(tzinfo=timezone.utc)
            yield ",".join(csv_cell(v) for v in (
                ts.astimezone(tz).isoformat(timespec="seconds"), names.get(a.user_id, ""), a.action, a.ip or "",
                _json.dumps(a.detail or {}, ensure_ascii=False, separators=(",", ":"), default=str), a.node or "")) + "\r\n"

    stamp = datetime.now(tz).strftime("%Y%m%d-%H%M")
    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="auditlog-{stamp}.csv"',
                                      "Cache-Control": "no-store"})


# --- wie al via een groep binnenkwam (ronde 5 nr. 3) ----------------------------------------------------------------

@router.get("/groep-logins")
async def group_logins(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Wie al eens via een Authentik-groep binnenkwam (de melding van first_group_login), nieuwste eerst."""
    row = await db.get(AppState, GROUP_LOGINS)
    out = []
    for key, v in (row.value or {}).items() if row else []:
        group, _, name = key.partition("|")
        v = v if isinstance(v, dict) else {"at": str(v)}
        out.append({"key": key, "at": v.get("at"), "group": v.get("group") or group, "name": v.get("name") or name,
                    "user": v.get("user"), "ip": v.get("ip"), "via": v.get("via")})
    out.sort(key=lambda x: x["at"] or "", reverse=True)
    return out


@router.delete("/groep-logins")
async def forget_group_logins(request: Request, key: str | None = None, user: User = Depends(current_user),
                              db: AsyncSession = Depends(get_db)):
    """Vergeten (één naam, of zonder key allemaal): de volgende login via die groep geeft weer een melding."""
    if viewer.is_viewer(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, viewer.DENIED)
    row = await db.get(AppState, GROUP_LOGINS)
    seen = dict(row.value or {}) if row else {}
    if key is None:
        gone = len(seen)
        seen = {}
    elif key in seen:
        seen.pop(key)
        gone = 1
    else:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Niet gevonden")
    if row is not None:
        row.value = seen
    await audit(db, request, user, "groep_logins_vergeten", aantal=gone, **({"key": key[:200]} if key else {}))
    await db.commit()
    return {"vergeten": gone}


class GroupSessionIn(BaseModel):
    dagen: int | None = Field(default=None, ge=1, le=90)  # None: zoals elke sessie


@router.get("/groep-sessie")
async def get_group_session(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Hoe lang een sessie via een Authentik-groep geldt (ronde 6 nr. 2), en hoe lang een gewone sessie."""
    return {"dagen": await group_session_days(db), "standaard": get_settings().session_days}


@router.put("/groep-sessie")
async def put_group_session(data: GroupSessionIn, request: Request, user: User = Depends(current_user),
                            db: AsyncSession = Depends(get_db)):
    """Korter maken geldt meteen ook voor wie al via een groep binnen is: die sessies lopen dan uiterlijk af na de
    nieuwe duur, gerekend vanaf hun aanmelding."""
    if viewer.is_viewer(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, viewer.DENIED)
    row = await db.get(AppState, GROUP_SESSION)
    if row is None:
        db.add(AppState(key=GROUP_SESSION, value={"dagen": data.dagen}))
    else:
        row.value = {"dagen": data.dagen}
    shortened = 0
    if data.dagen:
        for sess in (await db.execute(select(Session).where(Session.via_group.is_not(None)))).scalars():
            created = sess.created_at.replace(tzinfo=sess.created_at.tzinfo or timezone.utc)
            end = created + timedelta(days=data.dagen)
            if sess.expires_at.replace(tzinfo=sess.expires_at.tzinfo or timezone.utc) > end:
                sess.expires_at = end
                shortened += 1
    await audit(db, request, user, "groep_sessie", dagen=data.dagen, ingekort=shortened)
    await db.commit()
    return {"dagen": data.dagen, "standaard": get_settings().session_days, "ingekort": shortened}
