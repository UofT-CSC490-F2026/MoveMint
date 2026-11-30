"""Clinics, clinic members, clinician invites and patient care teams (docs/backend-handover.md, Clinics and
care teams).

Existing data: each clinician becomes head of their own one-person clinic ("<first name>'s clinic"), each
patient with a clinician gets a care team of that clinician (main, full access), and each referral code gets
its clinician's clinic.

patients.clinician_id stays, kept equal to the main clinician, and is dropped in a later migration.
referral_codes.clinic_id stays nullable until code creation sets it (build step 6).

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-28
"""

from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'clinics',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_clinics')),
    )
    op.create_table(
        'clinic_members',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clinic_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('joined_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('head', 'clinician')", name=op.f('ck_clinic_members_role_valid')),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id'], name=op.f('fk_clinic_members_clinic_id_clinics'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_clinic_members_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_clinic_members')),
    )
    op.create_index(op.f('ix_clinic_members_clinic_id'), 'clinic_members', ['clinic_id'], unique=False)
    op.create_index('uq_clinic_members_active_user', 'clinic_members', ['user_id'], unique=True,
                    postgresql_where=sa.text('removed_at IS NULL'), sqlite_where=sa.text('removed_at IS NULL'))

    op.create_table(
        'clinician_invites',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('clinic_id', sa.Uuid(), nullable=False),
        sa.Column('first_name', sa.String(length=100), nullable=False),
        sa.Column('email', sa.String(length=254), nullable=True),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('invited_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('accepted_user_id', sa.Uuid(), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('delivery', sa.String(length=16), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sends', sa.Integer(), server_default='0', nullable=False),
        sa.CheckConstraint("role IN ('head', 'clinician')", name=op.f('ck_clinician_invites_role_valid')),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id'], name=op.f('fk_clinician_invites_clinic_id_clinics'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['invited_by'], ['users.id'], name=op.f('fk_clinician_invites_invited_by_users'),
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['accepted_user_id'], ['users.id'],
                                name=op.f('fk_clinician_invites_accepted_user_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_clinician_invites')),
    )
    op.create_index(op.f('ix_clinician_invites_clinic_id'), 'clinician_invites', ['clinic_id'], unique=False)
    op.create_index('uq_clinician_invites_open_email', 'clinician_invites', ['email'], unique=True,
                    postgresql_where=sa.text('email IS NOT NULL'), sqlite_where=sa.text('email IS NOT NULL'))

    op.create_table(
        'patient_care_team',
        sa.Column('patient_id', sa.Uuid(), nullable=False),
        sa.Column('clinician_id', sa.Uuid(), nullable=False),
        sa.Column('access', sa.String(length=8), nullable=False),
        sa.Column('is_main', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('added_by', sa.Uuid(), nullable=True),
        sa.Column('added_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("access IN ('full', 'view')", name=op.f('ck_patient_care_team_access_valid')),
        sa.CheckConstraint("NOT is_main OR access = 'full'", name=op.f('ck_patient_care_team_main_has_full_access')),
        sa.ForeignKeyConstraint(['patient_id'], ['users.id'], name=op.f('fk_patient_care_team_patient_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['clinician_id'], ['users.id'], name=op.f('fk_patient_care_team_clinician_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['added_by'], ['users.id'], name=op.f('fk_patient_care_team_added_by_users'),
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('patient_id', 'clinician_id', name=op.f('pk_patient_care_team')),
    )
    op.create_index(op.f('ix_patient_care_team_clinician_id'), 'patient_care_team', ['clinician_id'], unique=False)
    op.create_index('uq_patient_care_team_one_main', 'patient_care_team', ['patient_id'], unique=True,
                    postgresql_where=sa.text('is_main'), sqlite_where=sa.text('is_main'))

    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.add_column(sa.Column('clinic_id', sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(op.f('fk_referral_codes_clinic_id_clinics'), 'clinics', ['clinic_id'], ['id'],
                                    ondelete='CASCADE')
        batch_op.create_index(op.f('ix_referral_codes_clinic_id'), ['clinic_id'], unique=False)

    _fill_in(op.get_bind())


def _fill_in(connection):
    """Each clinician heads their own clinic; each patient's clinician becomes their main clinician."""
    users = sa.table('users', sa.column('id', sa.Uuid()), sa.column('role', sa.String()),
                     sa.column('first_name', sa.String()))
    patients = sa.table('patients', sa.column('user_id', sa.Uuid()), sa.column('clinician_id', sa.Uuid()))
    codes = sa.table('referral_codes', sa.column('clinician_id', sa.Uuid()), sa.column('clinic_id', sa.Uuid()))
    clinics = sa.table('clinics', sa.column('id', sa.Uuid()), sa.column('name', sa.String()),
                       sa.column('created_at', sa.DateTime(timezone=True)))
    members = sa.table('clinic_members', sa.column('clinic_id', sa.Uuid()), sa.column('user_id', sa.Uuid()),
                       sa.column('role', sa.String()), sa.column('joined_at', sa.DateTime(timezone=True)))
    team = sa.table('patient_care_team', sa.column('patient_id', sa.Uuid()), sa.column('clinician_id', sa.Uuid()),
                    sa.column('access', sa.String()), sa.column('is_main', sa.Boolean()),
                    sa.column('added_at', sa.DateTime(timezone=True)))

    now = datetime.now(timezone.utc)
    clinicians = connection.execute(sa.select(users.c.id, users.c.first_name)
                                    .where(users.c.role == 'clinician')).all()
    for clinician_id, first_name in clinicians:
        clinic_id = uuid.uuid4()
        connection.execute(clinics.insert().values(id=clinic_id, name=f"{first_name}'s clinic"[:100], created_at=now))
        connection.execute(members.insert().values(clinic_id=clinic_id, user_id=clinician_id, role='head',
                                                   joined_at=now))
        connection.execute(codes.update().where(codes.c.clinician_id == clinician_id).values(clinic_id=clinic_id))

    assigned = connection.execute(sa.select(patients.c.user_id, patients.c.clinician_id)
                                  .where(patients.c.clinician_id.is_not(None))).all()
    for patient_id, clinician_id in assigned:
        connection.execute(team.insert().values(patient_id=patient_id, clinician_id=clinician_id, access='full',
                                                is_main=True, added_at=now))


def downgrade():
    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.drop_index(op.f('ix_referral_codes_clinic_id'))
        batch_op.drop_constraint(op.f('fk_referral_codes_clinic_id_clinics'), type_='foreignkey')
        batch_op.drop_column('clinic_id')
    op.drop_index('uq_patient_care_team_one_main', table_name='patient_care_team')
    op.drop_index(op.f('ix_patient_care_team_clinician_id'), table_name='patient_care_team')
    op.drop_table('patient_care_team')
    op.drop_index('uq_clinician_invites_open_email', table_name='clinician_invites')
    op.drop_index(op.f('ix_clinician_invites_clinic_id'), table_name='clinician_invites')
    op.drop_table('clinician_invites')
    op.drop_index('uq_clinic_members_active_user', table_name='clinic_members')
    op.drop_index(op.f('ix_clinic_members_clinic_id'), table_name='clinic_members')
    op.drop_table('clinic_members')
    op.drop_table('clinics')
