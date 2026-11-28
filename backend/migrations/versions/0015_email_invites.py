"""Invite a patient by email: a referral code that remembers who it was sent to.

The email is kept only while the invite can still be used: it is cleared when the code is redeemed,
cancelled or runs out (invites.py). The first name stays, so the clinician's list still says who it was for.

A patient can now redeem more than one code over time (an existing account joining a new clinician),
so referral_codes.patient_id is no longer unique.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.add_column(sa.Column('invite_first_name', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('invite_email', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('invite_delivery', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('invite_sent_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('invite_sends', sa.Integer(), server_default='0', nullable=False))
        batch_op.drop_constraint('uq_referral_codes_patient_id', type_='unique')
        batch_op.create_index('ix_referral_codes_patient_id', ['patient_id'], unique=False)


def downgrade():
    # Only the newest code per patient can keep its patient_id under the old one-code rule.
    op.execute(
        "UPDATE referral_codes SET patient_id = NULL WHERE patient_id IS NOT NULL AND redeemed_at < "
        "(SELECT max(r.redeemed_at) FROM referral_codes r WHERE r.patient_id = referral_codes.patient_id)")
    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.drop_index('ix_referral_codes_patient_id')
        batch_op.create_unique_constraint('uq_referral_codes_patient_id', ['patient_id'])
        batch_op.drop_column('invite_sends')
        batch_op.drop_column('invite_sent_at')
        batch_op.drop_column('invite_delivery')
        batch_op.drop_column('invite_email')
        batch_op.drop_column('invite_first_name')
