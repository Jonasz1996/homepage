"""eerlijkere gezondheid: een kanttekening bij een gezonde check (zelfondertekend certificaat op een privé-IP)

Revision ID: 0028
Revises: 0027
"""
from alembic import op
import sqlalchemy as sa

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('service_state', sa.Column('note', sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column('service_state', 'note')
