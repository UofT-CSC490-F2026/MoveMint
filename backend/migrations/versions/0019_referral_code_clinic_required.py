"""Every referral code belongs to a clinic (the one the patient joins).

Codes made since 0018 already have one. Before making the column required, this fills in the rest: a
clinician with no active clinic (added since 0018 with the old add-clinician command) becomes head of
their own clinic, as in 0018, and each code gets its clinician's clinic.

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-28
"""

from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    users = sa.table('users', sa.column('id', sa.Uuid()), sa.column('role', sa.String()),
                     sa.column('first_name', sa.String()))
    clinics = sa.table('clinics', sa.column('id', sa.Uuid()), sa.column('name', sa.String()),
                       sa.column('created_at', sa.DateTime(timezone=True)))
    members = sa.table('clinic_members', sa.column('clinic_id', sa.Uuid()), sa.column('user_id', sa.Uuid()),
                       sa.column('role', sa.String()), sa.column('joined_at', sa.DateTime(timezone=True)),
                       sa.column('removed_at', sa.DateTime(timezone=True)))
    codes = sa.table('referral_codes', sa.column('clinician_id', sa.Uuid()), sa.column('clinic_id', sa.Uuid()))

    now = datetime.now(timezone.utc)
    active = sa.select(members.c.user_id).where(members.c.removed_at.is_(None))
    homeless = connection.execute(sa.select(users.c.id, users.c.first_name)
                                  .where(users.c.role == 'clinician', users.c.id.not_in(active))).all()
    for clinician_id, first_name in homeless:
        clinic_id = uuid.uuid4()
        connection.execute(clinics.insert().values(id=clinic_id, name=f"{first_name}'s clinic"[:100], created_at=now))
        connection.execute(members.insert().values(clinic_id=clinic_id, user_id=clinician_id, role='head',
                                                   joined_at=now))

    # The clinic a code's clinician is in now, or for one who has since left, the last clinic they were in.
    latest = (sa.select(members.c.clinic_id).where(members.c.user_id == codes.c.clinician_id)
              .order_by(members.c.removed_at.is_(None).desc(), members.c.joined_at.desc()).limit(1)
              .scalar_subquery())
    connection.execute(codes.update().where(codes.c.clinic_id.is_(None)).values(clinic_id=latest))
    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.alter_column('clinic_id', existing_type=sa.Uuid(), nullable=False)


def downgrade():
    with op.batch_alter_table('referral_codes') as batch_op:
        batch_op.alter_column('clinic_id', existing_type=sa.Uuid(), nullable=True)
