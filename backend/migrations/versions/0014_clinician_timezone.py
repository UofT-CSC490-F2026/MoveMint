"""A time zone for clinicians, so the times in their alert emails are their own.

Patients keep theirs on patients.timezone (it decides which day their exercises count for).

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-26
"""

from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('timezone', sa.String(length=64), nullable=True))


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('timezone')
