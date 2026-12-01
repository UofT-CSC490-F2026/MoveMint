"""App tables in Postgres (decisions doc, section 2). Pose data itself stays in S3 / the pipeline.

exercise_id is a plain string matching frontend/src/data/exercises.js, so there is no exercises table.
"""

from datetime import date, datetime, time
import secrets
import uuid
from functools import cache
from zoneinfo import available_timezones

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, Time, Uuid,
                        false, func, text)
from sqlalchemy.orm import Mapped, mapped_column, validates

from .db import Base, JSONType
from .exercises import POSITIONS as _REGISTRY_POSITIONS

ROLES = ("patient", "clinician")
MODES = ("manual", "live")
KINDS = ("reps", "hold")
FEELINGS = ("easy", "just_right", "hard")
# The prescription (plan_items): which side, where they are, which days. POSITIONS is the registry's list.
SIDES = ("left", "right")  # NULL: both sides (exercises done on each side), or not applicable
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # date.weekday() order
POSITIONS = tuple(sorted(_REGISTRY_POSITIONS))  # seated, standing, standing_with_support
MAX_SETS = 5
MAX_REST_SECONDS = 300
# How an exercise was introduced (see Baseline). carried_over = already being done before baselines existed.
# self_guided: in a free account's starter plan (self_guided.py), not introduced by a clinician.
BASELINE_METHODS = ("camera", "in_person", "carried_over", "self_guided")
SESSION_PURPOSES = ("home", "baseline")
# active: doing the programme. paused: on hold (e.g. a hospital stay); discharged: finished. Neither paused
# nor discharged patients see exercises or get reminders; "I feel unwell" always works.
PATIENT_STATUSES = ("active", "paused", "discharged")
# care_team: joined with a referral code; exercises unlock when the care team introduces them.
# free: signed up on their own (POST /api/patients/self), with a starter plan and no care team.
TIERS = ("free", "care_team")
TEXT_SIZES = ("standard", "large", "largest")
CONTRASTS = ("standard", "high")
CAMERA_LAYOUTS = ("side", "big", "mirror")
ALERT_RECIPIENTS = ("clinician", "emergency_contact")
ALERT_CHANNELS = ("email", "sms")
# pending: not tried yet. sent: handed to the email/text service. logged: written to the log only (dev).
# failed: tried and failed (retried later). skipped: couldn't be sent (no address, number not textable).
ALERT_STATUSES = ("pending", "sent", "logged", "failed", "skipped")
# Clinics (docs/backend-handover.md, Clinics and care teams). A head is a clinician with extra permissions.
CLINIC_ROLES = ("head", "clinician")
# A care-team member's access to one patient: full, or view (read and add notes only).
CARE_TEAM_ACCESS = ("full", "view")
# Where "today" is worked out for a patient's plan and progress. The project is in Toronto.
DEFAULT_TIMEZONE = "America/Toronto"


@cache
def _known_zones():
    # available_timezones() can include system files that aren't zones ("localtime", "posixrules")
    # and duplicate trees ("posix/...", "right/..."), depending on the machine.
    not_zones = {"localtime", "posixrules", "Factory"}
    return frozenset(name for name in available_timezones()
                     if name not in not_zones and not name.startswith(("posix/", "right/")))


def known_timezone(name):
    """True for a real IANA zone name such as America/Toronto (not file names like "localtime")."""
    return isinstance(name, str) and name in _known_zones()


def _in(column, values):
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def new_participant_id():
    """Random, never derived from the user's email or id: it ends up in S3 folder names.

    Matches the pipeline's ID pattern ([A-Za-z0-9][A-Za-z0-9_.-]{0,63}).
    """
    return f"p{secrets.token_hex(8)}"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="role_valid"),
        # Every patient has a participant_id; clinicians have none.
        CheckConstraint("(role = 'patient') = (participant_id IS NOT NULL)", name="patient_has_participant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    role: Mapped[str] = mapped_column(String(16))
    # Set once at signup and never changed: the patient's baseline is keyed by it.
    participant_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    first_name: Mapped[str] = mapped_column(String(100))
    # Cognito's user ID ("sub"). Filled in by build step 3.
    cognito_sub: Mapped[str | None] = mapped_column(String(64), unique=True)
    # Clinicians: where "felt unwell" alerts are emailed. Set when the clinician is added (admin.py).
    alert_email: Mapped[str | None] = mapped_column(String(254))
    # Text size and colours (frontend lib/display.js), so they follow the person to any device.
    # NULL = not chosen (contrast then follows the device's own setting).
    display_text_size: Mapped[str | None] = mapped_column(String(16))
    display_contrast: Mapped[str | None] = mapped_column(String(16))
    # No longer used: there is one camera view now (full screen). Kept for one release, then dropped.
    display_camera_layout: Mapped[str | None] = mapped_column(String(16))
    # Whether the camera exercise shows its spoken coaching as words on screen. NULL = not chosen: shown.
    # (The frontend shows them anyway while sound is off, and always shows safety words and the count.)
    display_captions: Mapped[bool | None] = mapped_column(Boolean)
    # The camera view's skeleton (lines over the joints) and body outline (where to stand). NULL = not chosen: shown.
    display_skeleton: Mapped[bool | None] = mapped_column(Boolean)
    display_outline: Mapped[bool | None] = mapped_column(Boolean)
    # Clinicians: the zone their alert emails tell the time in (patients' zone is patients.timezone).
    # NULL = not chosen: Toronto.
    timezone: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Patient(Base):
    """Patient details beyond their login: their clinician, emergency contact and time zone.

    One row per patient user, created at sign-up (clinician = whoever issued their referral code).
    """

    __tablename__ = "patients"
    __table_args__ = (CheckConstraint(_in("status", PATIENT_STATUSES), name="status_valid"),
                      CheckConstraint(_in("tier", TIERS), name="tier_valid"),
                      CheckConstraint("birth_year IS NULL OR birth_year BETWEEN 1900 AND 2100", name="birth_year_range"))

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Year of birth, asked at sign-up: clinicians see "about 78". Only the year, so the record is less
    # identifying than a full date of birth. NULL for patients who joined before it was asked.
    birth_year: Mapped[int | None] = mapped_column(Integer)
    clinician_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    # IANA name, e.g. America/Toronto: decides which calendar day a result counts for.
    timezone: Mapped[str] = mapped_column(String(64), default=DEFAULT_TIMEZONE, server_default=DEFAULT_TIMEZONE)
    emergency_contact_name: Mapped[str | None] = mapped_column(String(100))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(32))
    emergency_contact_relationship: Mapped[str | None] = mapped_column(String(50))
    emergency_contact_email: Mapped[str | None] = mapped_column(String(254))
    # The patient agreed that their emergency contact is told (email, or text) when they report feeling unwell.
    notify_contact_when_unwell: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Daily reminder (reminders.py): at this local time, by email or text, to this address. NULL time = off.
    reminder_time: Mapped[time | None] = mapped_column(Time)
    reminder_channel: Mapped[str | None] = mapped_column(String(8))
    reminder_destination: Mapped[str | None] = mapped_column(String(254))
    reminder_last_sent_on: Mapped[date | None] = mapped_column(Date)  # the patient's calendar day
    # Where they are in the programme (lifecycle.py), when that last changed, and the clinician's reason.
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_reason: Mapped[str | None] = mapped_column(Text)
    # Free or with a care team (TIERS). Stored, not worked out from the care team, so a patient whose care
    # team is missing for any other reason stays locked rather than quietly becoming self-guided.
    tier: Mapped[str] = mapped_column(String(16), default="care_team", server_default="care_team")
    # Free accounts: their answers to the sign-up self-check, which chose their starter plan (self_guided.py).
    self_check: Mapped[dict | None] = mapped_column(JSONType)
    # They agreed their recordings may be used to improve MoveMint's models. Free accounts are asked at
    # sign-up. Nothing uses app recordings for training yet (data_pipeline/gold.py skips APP_DATASETS by
    # name); anything that starts to must keep only the participants with this set.
    training_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Joining a clinician with "Start fresh": the moment they joined. The care team sees their results, unwell
    # reports and audit log from then on only (planned/done counts from that day: patient_api.progress_view).
    history_shared_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    @validates("timezone")
    def _known_timezone(self, key, value):
        if not known_timezone(value):
            raise ValueError(f"Unknown time zone: {value!r}")
        return value


class ReferralCode(Base):
    __tablename__ = "referral_codes"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    clinician_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Set when a patient redeems the code; each code is used once. A patient can redeem another code
    # later (joining a new clinician), so this isn't unique.
    patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Email invites (invites.py). invite_first_name is set for every invite and kept; invite_email only
    # while the invite can be used (cleared when it's redeemed, cancelled or runs out), and only the
    # patient whose verified sign-in email matches it can redeem the code.
    invite_first_name: Mapped[str | None] = mapped_column(String(100))
    invite_email: Mapped[str | None] = mapped_column(String(254))
    # The last send: sent (to SES), logged (NOTIFY_MODE=log), not_sent (NOTIFY_MODE=off), failed.
    invite_delivery: Mapped[str | None] = mapped_column(String(16))
    invite_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invite_sends: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The clinic the patient joins by redeeming it: the creator's clinic when the code was made. The code
    # stops working if the creator leaves that clinic.
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinics.id", ondelete="CASCADE"), index=True)


class Clinic(Base):
    """A practice: its clinicians (ClinicMember) and, through them, its patients (CareTeamMember)."""

    __tablename__ = "clinics"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClinicMember(Base):
    """A clinician's membership of a clinic. Removing someone sets removed_at instead of deleting the row,
    so their notes and approvals still show who they were. One active membership per person."""

    __tablename__ = "clinic_members"
    __table_args__ = (
        CheckConstraint(_in("role", CLINIC_ROLES), name="role_valid"),
        Index("uq_clinic_members_active_user", "user_id", unique=True,
              postgresql_where=text("removed_at IS NULL"), sqlite_where=text("removed_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinics.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClinicianInvite(Base):
    """An emailed invite to join a clinic as a clinician or head. Accepted by signing in with that email.

    Like patient invites, email is kept only while the invite can be used (cleared when it's accepted,
    cancelled or runs out); first_name stays, so the head's list still says who it was for. One open
    invite per email address, across all clinics.
    """

    __tablename__ = "clinician_invites"
    __table_args__ = (
        CheckConstraint(_in("role", CLINIC_ROLES), name="role_valid"),
        Index("uq_clinician_invites_open_email", "email", unique=True,
              postgresql_where=text("email IS NOT NULL"), sqlite_where=text("email IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clinics.id", ondelete="CASCADE"), index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))  # lower-cased
    role: Mapped[str] = mapped_column(String(16))
    # The head who sent it; NULL when MoveMint did (create-clinic, invite-head).
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The last send, as for patient invites: sent, logged, not_sent, failed.
    delivery: Mapped[str | None] = mapped_column(String(16))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sends: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CareTeamMember(Base):
    """One clinician on one patient's care team. Exactly one member is the main clinician: they get the
    unwell emails and always have full access. patients.clinician_id is kept equal to them for now."""

    __tablename__ = "patient_care_team"
    __table_args__ = (
        CheckConstraint(_in("access", CARE_TEAM_ACCESS), name="access_valid"),
        CheckConstraint("NOT is_main OR access = 'full'", name="main_has_full_access"),
        Index("uq_patient_care_team_one_main", "patient_id", unique=True,
              postgresql_where=text("is_main"), sqlite_where=text("is_main")),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    clinician_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
                                                    index=True)
    access: Mapped[str] = mapped_column(String(8))
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlanItem(Base):
    """One exercise in a patient's plan. Today's plan = items active today, ordered by position."""

    __tablename__ = "plan_items"
    __table_args__ = (
        CheckConstraint("(target_reps IS NULL) <> (target_seconds IS NULL)", name="one_target"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="dates_in_order"),
        CheckConstraint(f"sets BETWEEN 1 AND {MAX_SETS}", name="sets_in_range"),
        CheckConstraint(f"side IS NULL OR {_in('side', SIDES)}", name="side_valid"),
        CheckConstraint(f"body_position IS NULL OR {_in('body_position', POSITIONS)}", name="body_position_valid"),
        CheckConstraint(f"rest_seconds IS NULL OR rest_seconds BETWEEN 0 AND {MAX_REST_SECONDS}", name="rest_in_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer)
    target_reps: Mapped[int | None] = mapped_column(Integer)
    target_seconds: Mapped[int | None] = mapped_column(Integer)
    minutes: Mapped[int] = mapped_column(Integer)
    # The prescription. target_reps / target_seconds are per set (and per side, for exercises done on
    # each side). Which values an exercise allows comes from the registry (exercises/<id>.json); the
    # API checks that, the database only what it can on its own.
    sets: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    side: Mapped[str | None] = mapped_column(String(8))  # "left" | "right"; NULL = both (or not applicable)
    # Where the patient is: seated | standing_with_support | standing (the API calls it "position";
    # the column "position" above is the item's place in the plan).
    body_position: Mapped[str | None] = mapped_column(String(32))
    load: Mapped[dict | None] = mapped_column(JSONType)  # {"description": "Red band", "kg"?: 0.5}
    rest_seconds: Mapped[int | None] = mapped_column(Integer)  # between sets; NULL = the app's default
    days_of_week: Mapped[list | None] = mapped_column(JSONType)  # ["mon", "wed", "fri"]; NULL = every day
    start_date: Mapped[date] = mapped_column(Date, default=date.today)
    end_date: Mapped[date | None] = mapped_column(Date)  # NULL = open-ended
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExerciseResult(Base):
    """One finished exercise, as saveExerciseResult() sends it (tap-to-count or camera)."""

    __tablename__ = "exercise_results"
    __table_args__ = (
        CheckConstraint(_in("mode", MODES), name="mode_valid"),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(f"feeling IS NULL OR {_in('feeling', FEELINGS)}", name="feeling_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_item_id: Mapped[int | None] = mapped_column(ForeignKey("plan_items.id", ondelete="SET NULL"))
    exercise_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(8))
    mode: Mapped[str] = mapped_column(String(8))
    target: Mapped[dict | None] = mapped_column(JSONType)       # e.g. {"reps": 10}
    # target: the prescription it was done against, as it was then ({"reps": 10, "sets": 2, "side": ...}).
    sides: Mapped[list] = mapped_column(JSONType)               # [{"side": null|"left"|"right", "reps", "seconds"}]
    # Set by set, when the app sends it: [{"set": 1, "sides": [...]}, ...]. sides holds the totals.
    sets: Mapped[list | None] = mapped_column(JSONType)
    stopped_early: Mapped[bool] = mapped_column(Boolean, default=False)
    feeling: Mapped[str | None] = mapped_column(String(16))
    # The camera upload this result came from, if any.
    session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.session_id", ondelete="SET NULL"))
    # The camera recording's own id (its session_id), sent even when the upload hasn't arrived yet: a late
    # upload is linked to this result by it (session_id is filled in then).
    recording_id: Mapped[str | None] = mapped_column(String(64), index=True)
    # What the browser saw during a camera session, as plain data: each rep and each message shown
    # ({version, recordingId, calibrationMs, liveReps, reps: [{rep, atMs, durationMs}], feedback: [{atMs, text, tone}]}).
    live_summary: Mapped[dict | None] = mapped_column(JSONType)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UnwellReport(Base):
    """'I feel unwell', as reportUnwell() sends it."""

    __tablename__ = "unwell_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_item_id: Mapped[int | None] = mapped_column(ForeignKey("plan_items.id", ondelete="SET NULL"))
    exercise_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSONType)      # what was done so far, e.g. {"sides": [...]}
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Set when their clinician has seen it. Until then the patient stays flagged "Felt unwell".
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Session(Base):
    """Index of uploaded camera sessions. The landmarks live in the landing location (S3 later)."""

    __tablename__ = "sessions"
    __table_args__ = (CheckConstraint(_in("purpose", SESSION_PURPOSES), name="purpose_valid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # insertion order, for newest-first
    session_id: Mapped[str] = mapped_column(String(64), unique=True)
    # As sent in the payload. From step 3 the server sets it from the signed-in user.
    participant_id: Mapped[str] = mapped_column(String(64), index=True)
    exercise_id: Mapped[str] = mapped_column(String(64))
    # Which set (1-5) and side ("left" / "right") this recording is, when the app says: one recording per set.
    set_index: Mapped[int | None] = mapped_column(Integer)
    side: Mapped[str | None] = mapped_column(String(8))
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    landed_path: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(16), default="processed")
    # "baseline" = recorded by a clinician in clinic, as a candidate baseline (see Baseline); "home" otherwise.
    purpose: Mapped[str] = mapped_column(String(16), default="home", server_default="home")
    # The clinician who recorded a baseline session; NULL for the patient's own uploads.
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # The exact POST /api/sessions response, returned again by GET /api/sessions.
    summary: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClinicianNote(Base):
    """A clinician's note on a patient. Add-only: never edited or deleted, so the record stays honest;
    a correction is a new note."""

    __tablename__ = "clinician_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlanChange(Base):
    """One saved plan change: who, when, from which day, and the plan as it was sent."""

    __tablename__ = "plan_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    start_date: Mapped[date] = mapped_column(Date)
    items: Mapped[list] = mapped_column(JSONType)  # [{"exerciseId", "target", "minutes"}] in order
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Baseline(Base):
    """A clinician's approved introduction to one exercise for one patient.

    The patient can't do an exercise at home until it has one. With the camera it is a recorded session
    of at least 3 usable reps that the clinician chose as the patient's ideal; exercises without a camera
    counter are marked as done together in clinic. Approving again replaces the current one (replaced_at),
    so earlier baselines are kept as history.
    """

    __tablename__ = "baselines"
    __table_args__ = (
        CheckConstraint(_in("method", BASELINE_METHODS), name="method_valid"),
        CheckConstraint("(method = 'camera') = (session_id IS NOT NULL)", name="camera_has_session"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(16))
    session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.session_id"))
    usable_reps: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Alert(Base):
    """One message about an unwell report, to the clinician (email) or the emergency contact (text).

    An outbox: written when the report is saved, then sent straight away; ones that failed are retried
    by the "send-alerts" command (migrate.py). The text is stored as sent, so it can be shown and audited.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(_in("recipient", ALERT_RECIPIENTS), name="recipient_valid"),
        CheckConstraint(_in("channel", ALERT_CHANNELS), name="channel_valid"),
        CheckConstraint(_in("status", ALERT_STATUSES), name="status_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unwell_report_id: Mapped[int] = mapped_column(ForeignKey("unwell_reports.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    recipient: Mapped[str] = mapped_column(String(32))
    channel: Mapped[str] = mapped_column(String(8))
    destination: Mapped[str | None] = mapped_column(String(254))  # email address or E.164 phone number
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Who did what to whose data, and when: every clinician view of a patient, and every change.

    Kept even when the people involved are deleted, so patient_id and actor_id are plain ids, not foreign
    keys. Never edited or deleted by the app. action is a short dotted name (audit.py ACTIONS).
    """

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    actor_role: Mapped[str] = mapped_column(String(16))  # patient, clinician, or system/admin
    patient_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)  # whose data, if one patient's
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict | None] = mapped_column(JSONType)  # ids and small facts, never health details
