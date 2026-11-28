"""Patients: each patient's clinician, emergency contact and time zone.

Existing patient users get a row too, linked to the clinician whose referral code they redeemed.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22
"""

from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('patients',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('clinician_id', sa.Uuid(), nullable=True),
    sa.Column('timezone', sa.String(length=64), server_default='America/Toronto', nullable=False),
    sa.Column('emergency_contact_name', sa.String(length=100), nullable=True),
    sa.Column('emergency_contact_phone', sa.String(length=32), nullable=True),
    sa.Column('emergency_contact_relationship', sa.String(length=50), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['clinician_id'], ['users.id'], name=op.f('fk_patients_clinician_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_patients_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_patients'))
    )
    op.create_index(op.f('ix_patients_clinician_id'), 'patients', ['clinician_id'], unique=False)

    # Backfill: every existing patient, with the clinician who issued the code they redeemed (if any).
    op.execute(
        "INSERT INTO patients (user_id, clinician_id) "
        "SELECT users.id, referral_codes.clinician_id FROM users "
        "LEFT JOIN referral_codes ON referral_codes.patient_id = users.id "
        "WHERE users.role = 'patient'"
    )


def downgrade():
    op.drop_index(op.f('ix_patients_clinician_id'), table_name='patients')
    op.drop_table('patients')
