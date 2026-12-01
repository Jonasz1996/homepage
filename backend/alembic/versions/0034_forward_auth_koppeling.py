"""forward-auth: een naam die al vanzelf (dezelfde naam) binnenkwam, wordt een expliciete koppeling (SSO-principe,
Jonas 2026-12-01: nooit meer vanzelf op dezelfde naam koppelen).

Alleen de laatste geslaagde login via forward-auth zonder groep, waarvan de naam gelijk is aan het account: die heeft
de eigenaar al gezien (⚿ → forward-auth, "laatst aangemeld"). Zo valt niemand buiten na de update; voor elke andere
naam moet je voortaan zelf koppelen.

Revision ID: 0034
Revises: 0033
"""
import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    row = bind.execute(sa.text("SELECT value FROM app_state WHERE key = 'forward_auth'")).first()
    if row is None or row[0] is None:
        return
    cfg = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    last = cfg.get("last") or {}
    name, user = str(last.get("name") or ""), str(last.get("user") or "")
    users = dict(cfg.get("users") or {})
    if not name or last.get("group") or name.lower() != user.lower() or name.lower() in users:
        return
    users[name.lower()[:64]] = user[:64]
    cfg["users"] = users
    bind.execute(sa.text("UPDATE app_state SET value = :v WHERE key = 'forward_auth'")
                 .bindparams(sa.bindparam("v", type_=sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'))),
                 {"v": cfg})


def downgrade() -> None:
    pass  # een koppeling laten staan kan geen kwaad
