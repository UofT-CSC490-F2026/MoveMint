from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from backend.app.db import Base

from .conftest import migrate

APP_TABLES = {"users", "patients", "referral_codes", "plan_items", "exercise_results", "unwell_reports", "sessions",
              "baselines", "clinics", "clinic_members", "clinician_invites", "patient_care_team"}


def test_upgrade_creates_every_table(engine):
    assert APP_TABLES <= set(inspect(engine).get_table_names())


def test_downgrade_and_upgrade_again(engine):
    migrate(engine, "base")
    assert not APP_TABLES & set(inspect(engine).get_table_names())
    migrate(engine, "head")
    assert APP_TABLES <= set(inspect(engine).get_table_names())


def test_models_match_migrations(engine):
    """Fails when a model changes without a new migration (run: alembic revision --autogenerate)."""
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}),
                                Base.metadata)
    assert diff == []


def test_0002_backfills_existing_patients(engine):
    """Patients who signed up before the patients table get a row, linked to their code's clinician."""
    from datetime import datetime, timedelta, timezone
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0001")
    users = {"lee": uuid.uuid4(), "ada": uuid.uuid4(), "bo": uuid.uuid4()}
    is_sqlite = engine.dialect.name == "sqlite"
    key = (lambda u: u.hex) if is_sqlite else (lambda u: u)
    with engine.begin() as connection:
        insert = text("INSERT INTO users (id, role, participant_id, first_name) VALUES (:id, :role, :pid, :name)")
        connection.execute(insert, {"id": key(users["lee"]), "role": "clinician", "pid": None, "name": "Lee"})
        connection.execute(insert, {"id": key(users["ada"]), "role": "patient", "pid": "pada000000000000", "name": "Ada"})
        connection.execute(insert, {"id": key(users["bo"]), "role": "patient", "pid": "pbo0000000000000", "name": "Bo"})
        connection.execute(text("INSERT INTO referral_codes (code, clinician_id, patient_id, expires_at, redeemed_at) "
                                "VALUES ('ABCD2345', :lee, :ada, :later, :now)"),
                           {"lee": key(users["lee"]), "ada": key(users["ada"]),
                            "later": datetime.now(timezone.utc) + timedelta(days=1), "now": datetime.now(timezone.utc)})
    migrate(engine, "head")
    with engine.connect() as connection:
        rows = dict(connection.execute(text("SELECT user_id, clinician_id FROM patients")).all())
    norm = lambda value: value if isinstance(value, uuid.UUID) else (uuid.UUID(value) if value else None)  # noqa: E731
    rows = {norm(k): norm(v) for k, v in rows.items()}
    assert rows == {users["ada"]: users["lee"], users["bo"]: None}


def test_0005_carries_over_exercises_already_done(engine):
    """Patients already doing an exercise get a carried_over baseline, so their plan doesn't lock."""
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0004")
    ada = uuid.uuid4()
    key = ada.hex if engine.dialect.name == "sqlite" else ada
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, role, participant_id, first_name) "
                                "VALUES (:id, 'patient', 'pada000000000000', 'Ada')"), {"id": key})
        for exercise in ("calf_raise", "calf_raise", "one_leg_stand"):
            connection.execute(text("INSERT INTO exercise_results (patient_id, exercise_id, kind, mode, sides, stopped_early) "
                                    "VALUES (:id, :exercise, 'reps', 'manual', '[]', false)"),
                               {"id": key, "exercise": exercise})
    migrate(engine, "0020")  # 0021 deletes these retired exercises
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT exercise_id, method FROM baselines ORDER BY exercise_id")).all()
    assert [tuple(row) for row in rows] == [("calf_raise", "carried_over"), ("one_leg_stand", "carried_over")]


def test_0018_puts_each_clinician_in_their_own_clinic(engine):
    """Each clinician heads a one-person clinic, each patient's clinician becomes their main clinician, and
    referral codes get their clinician's clinic. Patients with no clinician get no care team."""
    from datetime import datetime, timedelta, timezone
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0017")
    ids = {name: uuid.uuid4() for name in ("lee", "sam", "ada", "bo", "cy")}
    key = (lambda u: u.hex) if engine.dialect.name == "sqlite" else (lambda u: u)
    later = datetime.now(timezone.utc) + timedelta(days=1)
    with engine.begin() as connection:
        user = text("INSERT INTO users (id, role, participant_id, first_name) VALUES (:id, :role, :pid, :name)")
        for name, role in (("lee", "clinician"), ("sam", "clinician"), ("ada", "patient"), ("bo", "patient"),
                           ("cy", "patient")):
            connection.execute(user, {"id": key(ids[name]), "role": role, "name": name.title(),
                                      "pid": f"p{name}{'0' * 13}" if role == "patient" else None})
        patient = text("INSERT INTO patients (user_id, clinician_id) VALUES (:id, :clinician)")
        connection.execute(patient, {"id": key(ids["ada"]), "clinician": key(ids["lee"])})
        connection.execute(patient, {"id": key(ids["bo"]), "clinician": key(ids["sam"])})
        connection.execute(patient, {"id": key(ids["cy"]), "clinician": None})
        code = text("INSERT INTO referral_codes (code, clinician_id, expires_at) VALUES (:code, :clinician, :later)")
        connection.execute(code, {"code": "LEE23456", "clinician": key(ids["lee"]), "later": later})
        connection.execute(code, {"code": "SAM23456", "clinician": key(ids["sam"]), "later": later})
    migrate(engine, "head")

    norm = lambda value: value if isinstance(value, uuid.UUID) else uuid.UUID(value)  # noqa: E731
    with engine.connect() as connection:
        members = {norm(u): (norm(c), role) for u, c, role in connection.execute(
            text("SELECT user_id, clinic_id, role FROM clinic_members WHERE removed_at IS NULL")).all()}
        names = {norm(i): name for i, name in connection.execute(text("SELECT id, name FROM clinics")).all()}
        team = {(norm(p), norm(c), access, bool(main)) for p, c, access, main in connection.execute(
            text("SELECT patient_id, clinician_id, access, is_main FROM patient_care_team")).all()}
        codes = {code: norm(c) for code, c in connection.execute(
            text("SELECT code, clinic_id FROM referral_codes")).all()}

    assert set(members) == {ids["lee"], ids["sam"]}
    assert {role for _, role in members.values()} == {"head"}
    lee_clinic, sam_clinic = members[ids["lee"]][0], members[ids["sam"]][0]
    assert lee_clinic != sam_clinic
    assert names == {lee_clinic: "Lee's clinic", sam_clinic: "Sam's clinic"}
    assert team == {(ids["ada"], ids["lee"], "full", True), (ids["bo"], ids["sam"], "full", True)}
    assert codes == {"LEE23456": lee_clinic, "SAM23456": sam_clinic}


def _clinic_with(db, *roles):
    from backend.app.models import Clinic, ClinicMember, User

    clinic = Clinic(name="Test clinic")
    db.add(clinic)
    db.flush()
    people = []
    for i, role in enumerate(roles):
        person = User(role="clinician", first_name=f"C{i}")
        db.add(person)
        db.flush()
        db.add(ClinicMember(clinic_id=clinic.id, user_id=person.id, role=role))
        people.append(person)
    db.flush()
    return clinic, people


def test_one_active_membership_per_clinician(db):
    from datetime import datetime, timezone

    import pytest
    from sqlalchemy.exc import IntegrityError

    from backend.app.models import Clinic, ClinicMember

    clinic, (lee,) = _clinic_with(db, "head")
    other = Clinic(name="Other clinic")
    db.add(other)
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(ClinicMember(clinic_id=other.id, user_id=lee.id, role="clinician"))
    # Once removed, they can join again (the old row stays, for the record).
    db.query(ClinicMember).filter_by(user_id=lee.id).update({"removed_at": datetime.now(timezone.utc)})
    db.add(ClinicMember(clinic_id=other.id, user_id=lee.id, role="clinician"))
    db.flush()


def test_care_team_has_one_main_clinician_with_full_access(db, patient):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from backend.app.models import CareTeamMember

    _, (lee, sam, priya) = _clinic_with(db, "head", "clinician", "clinician")
    db.add(CareTeamMember(patient_id=patient.id, clinician_id=lee.id, access="full", is_main=True))
    db.add(CareTeamMember(patient_id=patient.id, clinician_id=sam.id, access="view"))
    db.flush()
    with pytest.raises(IntegrityError):  # a second main clinician
        with db.begin_nested():
            db.add(CareTeamMember(patient_id=patient.id, clinician_id=priya.id, access="full", is_main=True))
    with pytest.raises(IntegrityError):  # a main clinician with view-only access
        with db.begin_nested():
            db.query(CareTeamMember).filter_by(clinician_id=lee.id).update({"access": "view"})
    with pytest.raises(IntegrityError):  # an unknown access level
        with db.begin_nested():
            db.add(CareTeamMember(patient_id=patient.id, clinician_id=priya.id, access="edit"))


def test_one_open_clinician_invite_per_email(db):
    from datetime import datetime, timedelta, timezone

    import pytest
    from sqlalchemy.exc import IntegrityError

    from backend.app.models import ClinicianInvite

    clinic, (lee,) = _clinic_with(db, "head")
    later = datetime.now(timezone.utc) + timedelta(days=7)
    first = ClinicianInvite(clinic_id=clinic.id, first_name="Sam", email="sam@clinic.example", role="clinician",
                            invited_by=lee.id, expires_at=later)
    db.add(first)
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(ClinicianInvite(clinic_id=clinic.id, first_name="Sam", email="sam@clinic.example",
                                   role="clinician", expires_at=later))
    # A closed invite has its email cleared, so the address can be invited again; MoveMint's have no inviter.
    first.email, first.cancelled_at = None, datetime.now(timezone.utc)
    db.add(ClinicianInvite(clinic_id=clinic.id, first_name="Sam", email="sam@clinic.example", role="head",
                           expires_at=later))
    db.flush()


def test_0019_gives_every_code_a_clinic(engine):
    """A clinician added after 0018 without a clinic (old add-clinician) gets their own, and so do their codes."""
    from datetime import datetime, timedelta, timezone
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0018")
    kim = uuid.uuid4()
    key = kim.hex if engine.dialect.name == "sqlite" else kim
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, role, first_name) VALUES (:id, 'clinician', 'Kim')"),
                           {"id": key})
        connection.execute(text("INSERT INTO referral_codes (code, clinician_id, expires_at) VALUES "
                                "('KIM23456', :id, :later)"),
                           {"id": key, "later": datetime.now(timezone.utc) + timedelta(days=1)})
    migrate(engine, "head")
    with engine.connect() as connection:
        member = connection.execute(text("SELECT clinic_id, role FROM clinic_members WHERE user_id = :id"),
                                    {"id": key}).one()
        code_clinic = connection.scalar(text("SELECT clinic_id FROM referral_codes WHERE code = 'KIM23456'"))
        name = connection.scalar(text("SELECT name FROM clinics WHERE id = :id"), {"id": member.clinic_id})
    assert member.role == "head" and code_clinic == member.clinic_id and name == "Kim's clinic"


def test_0021_deletes_the_retired_exercises_and_keeps_the_rest(engine, db, patient):
    """calf_raise and one_leg_stand leave every table; plan history drops them, and a change that
    listed only them goes. Everything about other exercises stays."""
    from datetime import date

    from alembic import command
    from sqlalchemy import func, select

    from backend.app import models
    from .conftest import alembic_config

    keep = {"exercise_id": "sit_to_stand"}
    ended = {"target_reps": 10, "minutes": 2, "start_date": date(2026, 10, 1), "end_date": date(2026, 11, 1)}
    for exercise_id in ("calf_raise", "one_leg_stand", "sit_to_stand"):
        item = models.PlanItem(patient_id=patient.id, exercise_id=exercise_id, position=0, **ended)
        db.add(item)
        db.flush()
        db.add(models.ExerciseResult(patient_id=patient.id, plan_item_id=item.id, exercise_id=exercise_id,
                                     kind="reps", mode="manual", sides=[], stopped_early=False))
        db.add(models.Baseline(patient_id=patient.id, exercise_id=exercise_id, method="carried_over"))
        report = models.UnwellReport(patient_id=patient.id, plan_item_id=item.id, exercise_id=exercise_id)
        db.add(report)
        db.flush()
        db.add(models.Alert(unwell_report_id=report.id, patient_id=patient.id, recipient="clinician", channel="email",
                            body="Unwell"))
    step = lambda exercise_id: {"exerciseId": exercise_id, "target": {"reps": 10}, "minutes": 2}  # noqa: E731
    db.add_all([models.PlanChange(patient_id=patient.id, start_date=date(2026, 10, 1),
                                  items=[step("calf_raise"), step("sit_to_stand"), step("one_leg_stand")]),
                models.PlanChange(patient_id=patient.id, start_date=date(2026, 9, 1), items=[step("calf_raise")])])
    db.commit()
    db.close()

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0020")
    migrate(engine, "head")

    with engine.connect() as connection:
        for model in (models.PlanItem, models.ExerciseResult, models.Baseline, models.UnwellReport):
            assert connection.execute(select(model.exercise_id)).scalars().all() == [keep["exercise_id"]]
        assert connection.execute(select(func.count()).select_from(models.Alert)).scalar() == 1
        assert connection.execute(select(models.PlanChange.items)).scalars().all() == [[step("sit_to_stand")]]


def test_0022_keeps_the_contact_consent_both_ways(engine, db, patient):
    """Renaming the consent column keeps each patient's answer, on upgrade and on downgrade."""
    from alembic import command
    from sqlalchemy import inspect as inspect_db, select, text

    from backend.app import models
    from .conftest import alembic_config

    row = db.get(models.Patient, patient.id) or models.Patient(user_id=patient.id)
    db.add(row)
    row.notify_contact_when_unwell = True
    row.emergency_contact_email = "daniel@example.com"
    db.commit()
    db.close()

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0021")
    columns = {column["name"] for column in inspect_db(engine).get_columns("patients")}
    assert "text_contact_when_unwell" in columns and "emergency_contact_email" not in columns
    with engine.connect() as connection:
        assert connection.execute(text("SELECT text_contact_when_unwell FROM patients")).scalars().all() == [True]

    migrate(engine, "head")
    with engine.connect() as connection:
        rows = connection.execute(select(models.Patient.notify_contact_when_unwell,
                                         models.Patient.emergency_contact_email)).all()
    assert [tuple(r) for r in rows] == [(True, None)]
