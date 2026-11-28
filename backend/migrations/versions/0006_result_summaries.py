"""Camera results: the session summary and the recording's id.

The summary is each rep and each message shown; the recording's id lets a late upload be linked to its result.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('exercise_results') as batch_op:
        batch_op.add_column(sa.Column('recording_id', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('live_summary', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'),
                                      nullable=True))
        batch_op.create_index(batch_op.f('ix_exercise_results_recording_id'), ['recording_id'], unique=False)


def downgrade():
    with op.batch_alter_table('exercise_results') as batch_op:
        batch_op.drop_index(batch_op.f('ix_exercise_results_recording_id'))
        batch_op.drop_column('live_summary')
        batch_op.drop_column('recording_id')
