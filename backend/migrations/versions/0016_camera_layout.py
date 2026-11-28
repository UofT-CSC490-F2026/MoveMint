"""Camera exercise layout on the account (side by side, big camera or mirror), so it follows the person.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('display_camera_layout', sa.String(length=16), nullable=True))


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('display_camera_layout')
