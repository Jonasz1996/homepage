"""sessions.via_group: de groep bij Authentik waarmee de sessie binnenkwam (OIDC of forward-auth), om ze in te trekken
als die koppeling verdwijnt (BACKLOG ronde 3 nr. 1)

Revision ID: 0032
Revises: 0031
"""
from alembic import op
import sqlalchemy as sa

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('sessions', sa.Column('via_group', sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column('sessions', 'via_group')
