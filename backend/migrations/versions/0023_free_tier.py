"""Free accounts: patients who sign up without a referral code.

Adds patients.tier (free | care_team; every existing patient is care_team), patients.self_check (the
sign-up answers that chose a free account's starter plan), patients.training_consent (default false) and
patients.history_shared_since (the moment a free account joined a clinician with "Start fresh"). Baselines
get a "self_guided" method: exercises in a free account's starter plan.

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('tier', sa.String(length=16), server_default='care_team', nullable=False))
        batch_op.add_column(sa.Column('self_check', JSON, nullable=True))
        batch_op.add_column(sa.Column('training_consent', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('history_shared_since', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(op.f('ck_patients_tier_valid'), "tier IN ('free', 'care_team')")
    with op.batch_alter_table('baselines') as batch_op:
        batch_op.drop_constraint(op.f('ck_baselines_method_valid'), type_='check')
        batch_op.create_check_constraint(op.f('ck_baselines_method_valid'),
                                         "method IN ('camera', 'in_person', 'carried_over', 'self_guided')")


def downgrade():
    # Self-guided introductions have no older equivalent: they go, and the exercise is locked again.
    op.execute("DELETE FROM baselines WHERE method = 'self_guided'")
    with op.batch_alter_table('baselines') as batch_op:
        batch_op.drop_constraint(op.f('ck_baselines_method_valid'), type_='check')
        batch_op.create_check_constraint(op.f('ck_baselines_method_valid'),
                                         "method IN ('camera', 'in_person', 'carried_over')")
    with op.batch_alter_table('patients') as batch_op:
        batch_op.drop_constraint(op.f('ck_patients_tier_valid'), type_='check')
        batch_op.drop_column('history_shared_since')
        batch_op.drop_column('training_consent')
        batch_op.drop_column('self_check')
        batch_op.drop_column('tier')
