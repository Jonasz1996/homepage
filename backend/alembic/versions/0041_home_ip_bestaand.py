"""home_ip_bestaand: "je eigen publieke IP telt als thuis" standaard uit, bestaande installaties houden het aan

Review van 0.10.2: achter CGNAT of een gedeeld IP delen vreemden je publieke IP, en dan telden ze als thuis
(outside.where). Vanaf nu staat het standaard uit (outside.settings). Een installatie die al een account heeft en nooit
zelf koos, had het aan: dat schrijven we hier vast, zodat zo'n dashboard na de update niet plots "van buitenaf" ziet.
Uitzetten kan in ⚿ → van buitenaf.

Revision ID: 0041
Revises: 0040
"""
import sqlalchemy as sa
from alembic import op

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "INSERT INTO app_state (key, value, updated_at) "
        "SELECT 'outside', CAST('{\"home_ip\": true}' AS jsonb), now() "
        "WHERE EXISTS (SELECT 1 FROM users) AND NOT EXISTS (SELECT 1 FROM app_state WHERE key = 'outside')"))
    bind.execute(sa.text(
        "UPDATE app_state SET value = value || CAST('{\"home_ip\": true}' AS jsonb) "
        "WHERE key = 'outside' AND NOT (value ? 'home_ip') AND EXISTS (SELECT 1 FROM users)"))


def downgrade() -> None:
    pass
