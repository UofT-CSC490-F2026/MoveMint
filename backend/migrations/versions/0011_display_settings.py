"""Text size and colours on the account, so they follow the person to any device.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('display_text_size', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('display_contrast', sa.String(length=16), nullable=True))


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('display_contrast')
        batch_op.drop_column('display_text_size')
