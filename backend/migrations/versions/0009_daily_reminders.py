"""Daily reminders: when, how and where each patient wants "your exercises are ready".

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('reminder_time', sa.Time(), nullable=True))
        batch_op.add_column(sa.Column('reminder_channel', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('reminder_destination', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('reminder_last_sent_on', sa.Date(), nullable=True))


def downgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.drop_column('reminder_last_sent_on')
        batch_op.drop_column('reminder_destination')
        batch_op.drop_column('reminder_channel')
        batch_op.drop_column('reminder_time')
