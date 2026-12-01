"""audit_log.node: welke node van het dashboard het verzoek afhandelde (BACKLOG ronde 32 nr. 2)

Met drie nodes achter één VIP zie je zo waar een login of wijziging gebeurde. Oude regels blijven leeg.

Revision ID: 0038
Revises: 0037
"""
import sqlalchemy as sa
from alembic import op

revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('audit_log', sa.Column('node', sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column('audit_log', 'node')
