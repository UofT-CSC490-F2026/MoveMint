"""Unwell alerts: an outbox of emails to clinicians and texts to emergency contacts.

Adds users.alert_email (clinicians) and patients.text_contact_when_unwell (the patient's consent).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('alert_email', sa.String(length=254), nullable=True))
    with op.batch_alter_table('patients') as batch_op:
        batch_op.add_column(sa.Column('text_contact_when_unwell', sa.Boolean(), server_default=sa.false(),
                                      nullable=False))
    op.create_table('alerts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('unwell_report_id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('recipient', sa.String(length=32), nullable=False),
    sa.Column('channel', sa.String(length=8), nullable=False),
    sa.Column('destination', sa.String(length=254), nullable=True),
    sa.Column('subject', sa.String(length=200), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("recipient IN ('clinician', 'emergency_contact')", name=op.f('ck_alerts_recipient_valid')),
    sa.CheckConstraint("channel IN ('email', 'sms')", name=op.f('ck_alerts_channel_valid')),
    sa.CheckConstraint("status IN ('pending', 'sent', 'logged', 'failed', 'skipped')",
                       name=op.f('ck_alerts_status_valid')),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_alerts_patient_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['unwell_report_id'], ['unwell_reports.id'],
                            name=op.f('fk_alerts_unwell_report_id_unwell_reports'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alerts'))
    )
    op.create_index(op.f('ix_alerts_patient_id'), 'alerts', ['patient_id'], unique=False)
    op.create_index(op.f('ix_alerts_unwell_report_id'), 'alerts', ['unwell_report_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_alerts_unwell_report_id'), table_name='alerts')
    op.drop_index(op.f('ix_alerts_patient_id'), table_name='alerts')
    op.drop_table('alerts')
    with op.batch_alter_table('patients') as batch_op:
        batch_op.drop_column('text_contact_when_unwell')
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('alert_email')
