"""Fuller prescriptions: sets, side, position, load, rest and days on each plan item; results set by
set; which set and side a camera recording is.

The API's "position" (seated, standing...) is the body_position column: plan_items.position is
already the item's place in the plan.

Existing plan items become 1 set, both sides (or not applicable), every day, with nothing else set:
exactly what they meant before. Existing results keep their sides; their sets stay NULL (one set).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-26
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade():
    with op.batch_alter_table('plan_items') as batch_op:
        batch_op.add_column(sa.Column('sets', sa.Integer(), server_default='1', nullable=False))
        batch_op.add_column(sa.Column('side', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('body_position', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('load', JSON, nullable=True))
        batch_op.add_column(sa.Column('rest_seconds', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('days_of_week', JSON, nullable=True))
        batch_op.create_check_constraint(op.f('ck_plan_items_sets_in_range'), 'sets BETWEEN 1 AND 5')
        batch_op.create_check_constraint(op.f('ck_plan_items_side_valid'), "side IS NULL OR side IN ('left', 'right')")
        batch_op.create_check_constraint(
            op.f('ck_plan_items_body_position_valid'),
            "body_position IS NULL OR body_position IN ('seated', 'standing', 'standing_with_support')")
        batch_op.create_check_constraint(op.f('ck_plan_items_rest_in_range'),
                                         'rest_seconds IS NULL OR rest_seconds BETWEEN 0 AND 300')
    with op.batch_alter_table('exercise_results') as batch_op:
        batch_op.add_column(sa.Column('sets', JSON, nullable=True))
    with op.batch_alter_table('sessions') as batch_op:
        batch_op.add_column(sa.Column('set_index', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('side', sa.String(length=8), nullable=True))


def downgrade():
    with op.batch_alter_table('sessions') as batch_op:
        batch_op.drop_column('side')
        batch_op.drop_column('set_index')
    with op.batch_alter_table('exercise_results') as batch_op:
        batch_op.drop_column('sets')
    with op.batch_alter_table('plan_items') as batch_op:
        batch_op.drop_constraint(op.f('ck_plan_items_rest_in_range'), type_='check')
        batch_op.drop_constraint(op.f('ck_plan_items_body_position_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_plan_items_side_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_plan_items_sets_in_range'), type_='check')
        batch_op.drop_column('days_of_week')
        batch_op.drop_column('rest_seconds')
        batch_op.drop_column('load')
        batch_op.drop_column('body_position')
        batch_op.drop_column('side')
        batch_op.drop_column('sets')
