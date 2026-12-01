"""services.tags: labels per tegel, om op te zoeken en te filteren (BACKLOG ronde 21 nr. 1)

Revision ID: 0033
Revises: 0032
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')


def upgrade() -> None:
    op.add_column('services', sa.Column('tags', JSON, nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column('services', 'tags')
