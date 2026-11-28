"""Words on screen during camera exercises (captions), on the account, so the choice follows the person.

The camera layout column (0016) is no longer used: there is one camera view now. It is kept for one
release so older apps that still send it keep working, then dropped.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-28
"""

from alembic import op
import sqlalchemy as sa

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('display_captions', sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('display_captions')
