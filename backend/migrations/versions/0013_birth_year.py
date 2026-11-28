"""Year of birth on patients, asked at sign-up, so clinicians see their patient's age.

Only the year (age to within a year), not a full date of birth: less identifying. Patients who joined
before this have none.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-26
"""

from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('birth_year', sa.Integer(), nullable=True))
        batch_op.create_check_constraint(op.f('ck_patients_birth_year_range'),
                                         'birth_year IS NULL OR birth_year BETWEEN 1900 AND 2100')


def downgrade():
    with op.batch_alter_table('patients') as batch_op:
        batch_op.drop_constraint(op.f('ck_patients_birth_year_range'), type_='check')
        batch_op.drop_column('birth_year')
