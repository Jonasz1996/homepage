"""audit_log: indexen op action en user_id (BACKLOG ronde 30 nr. 3)

Filteren in ⚿ → auditlog (soort, gebruiker) en de CSV blijven zo snel, ook met een log van jaren.

Revision ID: 0037
Revises: 0036
"""
from alembic import op

revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # varchar_pattern_ops: het filter is "begint met" (LIKE 'login%'), dat een gewone index niet gebruikt.
    op.create_index('ix_audit_log_action', 'audit_log', ['action'], postgresql_ops={'action': 'varchar_pattern_ops'})
    op.create_index('ix_audit_log_user_id', 'audit_log', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_audit_log_user_id', table_name='audit_log')
    op.drop_index('ix_audit_log_action', table_name='audit_log')
