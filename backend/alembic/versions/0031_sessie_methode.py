"""sessions.method: hoe de sessie aanmeldde (wachtwoord, authentik, forward), voor ⚿ → sessies en afmelden bij Authentik

Revision ID: 0031
Revises: 0030
"""
from alembic import op
import sqlalchemy as sa

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('sessions', sa.Column('method', sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column('sessions', 'method')
