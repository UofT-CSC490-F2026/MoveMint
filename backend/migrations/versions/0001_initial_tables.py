"""Initial app tables: users, referral codes, plans, results, unwell reports, session index.

Revision ID: 0001
Revises: 
Create Date: 2026-11-22 20:08:22.929504
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.String(length=64), nullable=False),
    sa.Column('participant_id', sa.String(length=64), nullable=False),
    sa.Column('exercise_id', sa.String(length=64), nullable=False),
    sa.Column('captured_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('landed_path', sa.String(length=1024), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('summary', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sessions')),
    sa.UniqueConstraint('session_id', name=op.f('uq_sessions_session_id'))
    )
    op.create_index(op.f('ix_sessions_participant_id'), 'sessions', ['participant_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('participant_id', sa.String(length=64), nullable=True),
    sa.Column('first_name', sa.String(length=100), nullable=False),
    sa.Column('cognito_sub', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.CheckConstraint("(role = 'patient') = (participant_id IS NOT NULL)", name=op.f('ck_users_patient_has_participant_id')),
    sa.CheckConstraint("role IN ('patient', 'clinician')", name=op.f('ck_users_role_valid')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('cognito_sub', name=op.f('uq_users_cognito_sub')),
    sa.UniqueConstraint('participant_id', name=op.f('uq_users_participant_id'))
    )
    op.create_table('plan_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('exercise_id', sa.String(length=64), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('target_reps', sa.Integer(), nullable=True),
    sa.Column('target_seconds', sa.Integer(), nullable=True),
    sa.Column('minutes', sa.Integer(), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.CheckConstraint('(target_reps IS NULL) <> (target_seconds IS NULL)', name=op.f('ck_plan_items_one_target')),
    sa.CheckConstraint('end_date IS NULL OR end_date >= start_date', name=op.f('ck_plan_items_dates_in_order')),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_plan_items_patient_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_plan_items'))
    )
    op.create_index(op.f('ix_plan_items_patient_id'), 'plan_items', ['patient_id'], unique=False)

    op.create_table('referral_codes',
    sa.Column('code', sa.String(length=16), nullable=False),
    sa.Column('clinician_id', sa.Uuid(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('redeemed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['clinician_id'], ['users.id'], name=op.f('fk_referral_codes_clinician_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_referral_codes_patient_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('code', name=op.f('pk_referral_codes')),
    sa.UniqueConstraint('patient_id', name=op.f('uq_referral_codes_patient_id'))
    )
    op.create_index(op.f('ix_referral_codes_clinician_id'), 'referral_codes', ['clinician_id'], unique=False)

    op.create_table('exercise_results',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('plan_item_id', sa.Integer(), nullable=True),
    sa.Column('exercise_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('mode', sa.String(length=8), nullable=False),
    sa.Column('target', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('sides', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('stopped_early', sa.Boolean(), nullable=False),
    sa.Column('feeling', sa.String(length=16), nullable=True),
    sa.Column('session_id', sa.String(length=64), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.CheckConstraint("feeling IS NULL OR feeling IN ('easy', 'just_right', 'hard')", name=op.f('ck_exercise_results_feeling_valid')),
    sa.CheckConstraint("kind IN ('reps', 'hold')", name=op.f('ck_exercise_results_kind_valid')),
    sa.CheckConstraint("mode IN ('manual', 'live')", name=op.f('ck_exercise_results_mode_valid')),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_exercise_results_patient_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['plan_item_id'], ['plan_items.id'], name=op.f('fk_exercise_results_plan_item_id_plan_items'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.session_id'], name=op.f('fk_exercise_results_session_id_sessions'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_exercise_results'))
    )
    op.create_index(op.f('ix_exercise_results_patient_id'), 'exercise_results', ['patient_id'], unique=False)

    op.create_table('unwell_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('plan_item_id', sa.Integer(), nullable=True),
    sa.Column('exercise_id', sa.String(length=64), nullable=True),
    sa.Column('details', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('reported_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_unwell_reports_patient_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['plan_item_id'], ['plan_items.id'], name=op.f('fk_unwell_reports_plan_item_id_plan_items'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_unwell_reports'))
    )
    op.create_index(op.f('ix_unwell_reports_patient_id'), 'unwell_reports', ['patient_id'], unique=False)



def downgrade():
    op.drop_index(op.f('ix_unwell_reports_patient_id'), table_name='unwell_reports')

    op.drop_table('unwell_reports')
    op.drop_index(op.f('ix_exercise_results_patient_id'), table_name='exercise_results')

    op.drop_table('exercise_results')
    op.drop_index(op.f('ix_referral_codes_clinician_id'), table_name='referral_codes')

    op.drop_table('referral_codes')
    op.drop_index(op.f('ix_plan_items_patient_id'), table_name='plan_items')

    op.drop_table('plan_items')
    op.drop_table('users')
    op.drop_index(op.f('ix_sessions_participant_id'), table_name='sessions')

    op.drop_table('sessions')
