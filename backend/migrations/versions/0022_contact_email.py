"""Emergency contact email: alerts to the contact can go by email instead of text.

Adds patients.emergency_contact_email and renames patients.text_contact_when_unwell to
notify_contact_when_unwell, since the consent now covers email as well as text. The consent values are kept.

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('emergency_contact_email', sa.String(length=254), nullable=True))
        batch_op.alter_column('text_contact_when_unwell', new_column_name='notify_contact_when_unwell')


def downgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.alter_column('notify_contact_when_unwell', new_column_name='text_contact_when_unwell')
        batch_op.drop_column('emergency_contact_email')
