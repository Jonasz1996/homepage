"""/.well-known/security.txt (RFC 9116), security-bundel 13/12: waar meld je een beveiligingslek.

Niets vast in de code: Contact is HOMEPAGE_SECURITY_CONTACT (mailto:… of https://…), anders het formulier voor een
private melding op de repository waar Over & updates releases zoekt (venster, HOMEPAGE_RELEASE_REPO of de origin van
de code), met SECURITY.md als Policy. Weet het dashboard geen van beide, dan 404: een security.txt zonder Contact is
ongeldig. Expires ligt altijd EXPIRES_DAYS vooruit (de RFC raadt minder dan een jaar aan)."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .db import get_db

router = APIRouter(tags=["security.txt"])
EXPIRES_DAYS = 180


def _contact_ok(v: str) -> bool:
    return v.startswith(("mailto:", "https://")) and not any(c in v for c in "\r\n ")


def build(contact: str | None, repo: dict | None, now: datetime | None = None) -> str | None:
    lines = []
    if contact and _contact_ok(contact):
        lines.append(f"Contact: {contact}")
    github = repo and str(repo.get("web", "")).startswith("https://github.com/")
    if github:
        lines.append(f"Contact: {repo['web']}/security/advisories/new")
    if not lines:
        return None
    now = now or datetime.now(timezone.utc)
    lines.append(f"Expires: {(now + timedelta(days=EXPIRES_DAYS)).replace(microsecond=0).isoformat().replace('+00:00', 'Z')}")
    if github:
        lines.append(f"Policy: {repo['web']}/security/policy")
    lines.append("Preferred-Languages: en, nl")
    return "\n".join(lines) + "\n"


@router.get("/.well-known/security.txt", include_in_schema=False)
@router.get("/api/security.txt", include_in_schema=False)
async def security_txt(db: AsyncSession = Depends(get_db)):
    from .routers.overupdates import effective, load_settings

    text = build(get_settings().security_contact.strip(), effective(await load_settings(db))["repo"])
    if text is None:
        return PlainTextResponse("Not Found\n", status_code=404)
    return PlainTextResponse(text, headers={"Cache-Control": "public, max-age=86400"})
