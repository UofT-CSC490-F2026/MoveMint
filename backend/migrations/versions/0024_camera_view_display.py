"""Camera view choices: show or hide the skeleton and the body outline.

Adds users.display_skeleton and users.display_outline. NULL = not chosen: both are shown, as before.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('display_skeleton', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('display_outline', sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('display_outline')
        batch_op.drop_column('display_skeleton')
