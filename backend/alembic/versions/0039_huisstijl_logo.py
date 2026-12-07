"""huisstijl_logo: het logo van de plugin Huisstijl (Jonas, 2026-12-07)

Revision ID: 0039
Revises: 0038
"""
import sqlalchemy as sa
from alembic import op

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'huisstijl_logo',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('mime', sa.String(40), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('sha', sa.String(64), nullable=False),
        sa.Column('bron', sa.String(500), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('huisstijl_logo')
