"""alleen-lezen account: een rol per gebruiker (admin of kijker)

Revision ID: 0029
Revises: 0028
"""
from alembic import op
import sqlalchemy as sa

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('role', sa.String(length=16), nullable=False, server_default='admin'))


def downgrade() -> None:
    op.drop_column('users', 'role')
