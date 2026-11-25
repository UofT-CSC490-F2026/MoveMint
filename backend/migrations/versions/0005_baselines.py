"""Baselines: an exercise is introduced in clinic before the patient can do it at home.

Adds the baselines table, and sessions.purpose / sessions.recorded_by for sessions a clinician records.
Exercises a patient has already done get a "carried_over" baseline, so nobody who is already exercising
finds their plan locked.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('sessions') as batch_op:
        batch_op.add_column(sa.Column('purpose', sa.String(length=16), server_default='home', nullable=False))
        batch_op.add_column(sa.Column('recorded_by', sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(op.f('fk_sessions_recorded_by_users'), 'users',
                                    ['recorded_by'], ['id'], ondelete='SET NULL')
        batch_op.create_check_constraint(op.f('ck_sessions_purpose_valid'), "purpose IN ('home', 'baseline')")

    op.create_table('baselines',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Uuid(), nullable=False),
    sa.Column('exercise_id', sa.String(length=64), nullable=False),
    sa.Column('method', sa.String(length=16), nullable=False),
    sa.Column('session_id', sa.String(length=64), nullable=True),
    sa.Column('usable_reps', sa.Integer(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('approved_by', sa.Uuid(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('replaced_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("method IN ('camera', 'in_person', 'carried_over')", name=op.f('ck_baselines_method_valid')),
    sa.CheckConstraint("(method = 'camera') = (session_id IS NOT NULL)", name=op.f('ck_baselines_camera_has_session')),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name=op.f('fk_baselines_approved_by_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_baselines_patient_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.session_id'], name=op.f('fk_baselines_session_id_sessions')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_baselines'))
    )
    op.create_index(op.f('ix_baselines_patient_id'), 'baselines', ['patient_id'], unique=False)

    op.execute(
        "INSERT INTO baselines (patient_id, exercise_id, method, note) "
        "SELECT DISTINCT patient_id, exercise_id, 'carried_over', 'Already doing this exercise before baselines' "
        "FROM exercise_results"
    )


def downgrade():
    op.drop_index(op.f('ix_baselines_patient_id'), table_name='baselines')
    op.drop_table('baselines')
    with op.batch_alter_table('sessions') as batch_op:
        batch_op.drop_constraint(op.f('ck_sessions_purpose_valid'), type_='check')
        batch_op.drop_constraint(op.f('fk_sessions_recorded_by_users'), type_='foreignkey')
        batch_op.drop_column('recorded_by')
        batch_op.drop_column('purpose')
