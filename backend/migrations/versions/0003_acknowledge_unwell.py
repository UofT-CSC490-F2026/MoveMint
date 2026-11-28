"""Unwell reports: who acknowledged them and when.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-23
"""

from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    # batch_alter_table: plain ALTER TABLE on Postgres; on SQLite (quick local tests) it rebuilds the table.
    with op.batch_alter_table('unwell_reports') as batch_op:
        batch_op.add_column(sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('acknowledged_by', sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(op.f('fk_unwell_reports_acknowledged_by_users'), 'users',
                                    ['acknowledged_by'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('unwell_reports') as batch_op:
        batch_op.drop_constraint(op.f('fk_unwell_reports_acknowledged_by_users'), type_='foreignkey')
        batch_op.drop_column('acknowledged_by')
        batch_op.drop_column('acknowledged_at')
