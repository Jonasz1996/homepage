"""runbooks: een opgeslagen reeks stappen over meerdere machines, en hun runs

Revision ID: 0030
Revises: 0029
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None

Json = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        'runbooks',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('steps', Json, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'runbook_runs',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('runbook_id', sa.Integer(), sa.ForeignKey('runbooks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('results', Json, nullable=False),
    )
    op.create_index('ix_runbook_runs_runbook_id', 'runbook_runs', ['runbook_id'])


def downgrade() -> None:
    op.drop_index('ix_runbook_runs_runbook_id', table_name='runbook_runs')
    op.drop_table('runbook_runs')
    op.drop_table('runbooks')
