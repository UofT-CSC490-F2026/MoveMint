"""Swap the retired exercises in current plans for the ones that replaced them.

calf_raise and one_leg_stand left the registry (exercises/*.json) for arm_abduction and side_leg_raise. A plan
item naming a retired exercise can't be saved again (PlanItemIn only takes registered exercises), so changing
any plan that still had one failed. This moves the plan items that are still running or start later:
calf_raise becomes arm_abduction, and one_leg_stand becomes side_leg_raise. one_leg_stand was a timed hold and
side leg raises are counted, so its target becomes 10 reps (the exercise's default). Positions and sides carry
over: both new exercises allow the old positions and are done on each side.

Ended plan items, results, sessions, unwell reports and baselines keep the old ids: they record what was
actually done. So the new exercises show as not yet introduced in clinic until a clinician records that.

Downgrade does nothing: an arm abduction can't be told apart from one that was a calf raise.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-28
"""

from datetime import date

from alembic import op
import sqlalchemy as sa

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None

REPLACED_DEFAULT_REPS = 10


def upgrade():
    items = sa.table('plan_items', sa.column('exercise_id', sa.String()), sa.column('target_reps', sa.Integer()),
                     sa.column('target_seconds', sa.Integer()), sa.column('end_date', sa.Date()))
    running = sa.or_(items.c.end_date.is_(None), items.c.end_date >= date.today())
    op.execute(items.update().where(running, items.c.exercise_id == 'calf_raise')
               .values(exercise_id='arm_abduction'))
    op.execute(items.update().where(running, items.c.exercise_id == 'one_leg_stand')
               .values(exercise_id='side_leg_raise', target_reps=REPLACED_DEFAULT_REPS, target_seconds=None))


def downgrade():
    pass
