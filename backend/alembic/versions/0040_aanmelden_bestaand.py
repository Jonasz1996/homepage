"""aanmelden_bestaand: een bestaande installatie houdt "thuis zonder login" (testinstallatie 14/12)

Vanaf nu meldt een verse installatie zich standaard aan (zonderlogin.DEFAULT = "uit"). Een installatie die al een
account heeft en nooit zelf een stand koos, draaide met de oude standaard "thuis": die schrijven we hier vast, zodat
zo'n dashboard na de update niet plots om een login vraagt.

Revision ID: 0040
Revises: 0039
"""
import sqlalchemy as sa
from alembic import op

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().execute(sa.text(
        "INSERT INTO app_state (key, value, updated_at) "
        "SELECT 'aanmelden', CAST('{\"mode\": \"thuis\"}' AS jsonb), now() "
        "WHERE EXISTS (SELECT 1 FROM users) AND NOT EXISTS (SELECT 1 FROM app_state WHERE key = 'aanmelden')"))


def downgrade() -> None:
    pass
