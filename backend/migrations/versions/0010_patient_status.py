"""Patient status: active, paused or discharged, with when and why.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=16), server_default='active', nullable=False))
        batch_op.add_column(sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('status_reason', sa.Text(), nullable=True))
        batch_op.create_check_constraint(op.f('ck_patients_status_valid'),
                                         "status IN ('active', 'paused', 'discharged')")


def downgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.drop_constraint(op.f('ck_patients_status_valid'), type_='check')
        batch_op.drop_column('status_reason')
        batch_op.drop_column('status_changed_at')
        batch_op.drop_column('status')
