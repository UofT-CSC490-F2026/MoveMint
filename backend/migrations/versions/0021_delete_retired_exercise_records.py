"""Delete what's left of the retired exercises, calf_raise and one_leg_stand.

0020 moved the plan items still running onto arm_abduction and side_leg_raise. This removes the rest,
so the retired exercises no longer show anywhere in the app: their results, unwell reports (and those
reports' alerts), baselines, sessions and ended plan items. Plan history keeps each change but drops
the retired exercises from it; a change that listed only retired exercises is deleted.

Audit events are kept: they record who looked at or changed what, not the exercises themselves.

Downgrade does nothing: deleted rows can't be brought back.

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None

RETIRED = ('calf_raise', 'one_leg_stand')
JSONType = sa.JSON().with_variant(JSONB(), 'postgresql')


def upgrade():
    connection = op.get_bind()
    reports = sa.table('unwell_reports', sa.column('id', sa.Integer()), sa.column('exercise_id', sa.String()))
    alerts = sa.table('alerts', sa.column('unwell_report_id', sa.Integer()))
    retired_reports = sa.select(reports.c.id).where(reports.c.exercise_id.in_(RETIRED))
    connection.execute(alerts.delete().where(alerts.c.unwell_report_id.in_(retired_reports)))
    connection.execute(reports.delete().where(reports.c.exercise_id.in_(RETIRED)))

    # Baselines before sessions: a baseline can point at the session it was approved from.
    for name in ('exercise_results', 'baselines', 'sessions', 'plan_items'):
        table = sa.table(name, sa.column('exercise_id', sa.String()))
        connection.execute(table.delete().where(table.c.exercise_id.in_(RETIRED)))

    changes = sa.table('plan_changes', sa.column('id', sa.Integer()), sa.column('items', JSONType))
    for change_id, items in connection.execute(sa.select(changes.c.id, changes.c['items'])).all():
        kept = [item for item in items or [] if item.get('exerciseId') not in RETIRED]
        if len(kept) == len(items or []):
            continue
        if kept:
            connection.execute(changes.update().where(changes.c.id == change_id).values(items=kept))
        else:
            connection.execute(changes.delete().where(changes.c.id == change_id))


def downgrade():
    pass
