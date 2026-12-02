"""Admin view and upkeep of who is in MoveMint, for the demo host (migrate.py commands).

    inventory      every clinic and user: role, clinic, care team and how much data each holds (counts only)
    seed-users     demo accounts people can sign in as: the Cognito users already exist (infra/scripts/
                   demo_users.py makes them and passes their subs); this adds the app side
    remove-user    a patient: deleted with all their data (as DELETE /api/me). A clinician: taken out of the
                   clinic and their care teams and unlinked from their login; their notes and approvals stay

The app stores no sign-in email for patients, so users are found by Cognito sub; demo_users.py looks the
email up in Cognito.
"""

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import func, select, update

from .access import membership, set_main_clinician
from .audit import record
from .models import (Baseline, CareTeamMember, Clinic, ClinicianInvite, ClinicianNote, ClinicMember,
                     ExerciseResult, Patient, PlanItem, ReferralCode, Session, UnwellReport, User, new_participant_id)

ROLES = ("head", "clinician", "patient")


def _counts(db, model, column):
    return dict(db.execute(select(column, func.count()).select_from(model).group_by(column)).all())


def inventory(db):
    """{clinics, users}: ids, first names, roles, links and counts. No emails, notes or health details."""
    clinics = {c.id: c for c in db.scalars(select(Clinic).order_by(Clinic.name))}
    members = {m.user_id: m for m in db.scalars(select(ClinicMember).order_by(ClinicMember.joined_at))}
    main = dict(db.execute(select(CareTeamMember.patient_id, CareTeamMember.clinician_id)
                           .where(CareTeamMember.is_main)).all())
    team_size = _counts(db, CareTeamMember, CareTeamMember.clinician_id)
    leads = {}
    for clinician_id in main.values():
        leads[clinician_id] = leads.get(clinician_id, 0) + 1
    data = {name: _counts(db, model, model.patient_id) for name, model in (
        ("planItems", PlanItem), ("results", ExerciseResult), ("unwellReports", UnwellReport))}
    data["baselines"] = dict(db.execute(select(Baseline.patient_id, func.count()).where(Baseline.replaced_at.is_(None))
                                        .group_by(Baseline.patient_id)).all())
    sessions = _counts(db, Session, Session.participant_id)
    notes = _counts(db, ClinicianNote, ClinicianNote.author_id)
    patients = {p.user_id: p for p in db.scalars(select(Patient))}
    users = []
    for user in db.scalars(select(User).order_by(User.role, User.created_at)):
        row = {"id": str(user.id), "role": user.role, "firstName": user.first_name, "cognitoSub": user.cognito_sub,
               "canSignIn": bool(user.cognito_sub) and not user.cognito_sub.startswith(("demo-", "dev-")),
               "createdAt": user.created_at.isoformat() if user.created_at else None}
        if user.role == "clinician":
            member = members.get(user.id)
            row.update(clinic=clinics[member.clinic_id].name if member else None,
                       clinicRole=member.role if member else None,
                       removed=bool(member and member.removed_at), mainClinicianOf=leads.get(user.id, 0),
                       careTeams=team_size.get(user.id, 0), notesWritten=notes.get(user.id, 0))
        else:
            details = patients.get(user.id)
            lead = main.get(user.id)
            lead_member = members.get(lead)
            row.update(status=details.status if details else None,
                       clinic=clinics[lead_member.clinic_id].name if lead_member else None,
                       mainClinicianId=str(lead) if lead else None,
                       emergencyContact=bool(details and details.emergency_contact_name),
                       **{name: counts.get(user.id, 0) for name, counts in data.items()},
                       recordings=sessions.get(user.participant_id, 0))
        users.append(row)
    clinic_rows = []
    for clinic in clinics.values():
        active = [m for m in members.values() if m.clinic_id == clinic.id and m.removed_at is None]
        open_invites = db.scalar(select(func.count()).select_from(ClinicianInvite).where(
            ClinicianInvite.clinic_id == clinic.id, ClinicianInvite.accepted_at.is_(None),
            ClinicianInvite.cancelled_at.is_(None), ClinicianInvite.email.is_not(None)))
        clinic_rows.append({"id": str(clinic.id), "name": clinic.name,
                            "heads": sum(m.role == "head" for m in active),
                            "clinicians": sum(m.role == "clinician" for m in active), "openInvites": open_invites})
    return {"clinics": clinic_rows, "users": users}


# ------------------------------------------------------------------------------------------------ seeding

# Each item: exerciseId, reps (per set and side), sets, position (seated | standing_with_support | standing),
# side (left | right; leave it out for both), minutes.
DEFAULT_PLAN = [
    {"exerciseId": "sit_to_stand", "reps": 10},
    {"exerciseId": "arm_abduction", "reps": 10, "sets": 2, "position": "standing"},
    {"exerciseId": "side_leg_raise", "reps": 10, "position": "standing_with_support"},
]


def _plan_items(patient, plan, start_date):
    return [PlanItem(patient_id=patient.id, position=position, exercise_id=item["exerciseId"],
                     target_reps=item.get("reps", 10), sets=item.get("sets", 1), body_position=item.get("position"),
                     side=item.get("side"), minutes=item.get("minutes", 3), start_date=start_date)
            for position, item in enumerate(plan)]


def _demo_results(db, patient, days, now):
    from .patient_api import prescription_snapshot
    items = db.scalars(select(PlanItem).where(PlanItem.patient_id == patient.id).order_by(PlanItem.position)).all()
    for day in range(1, days + 1):
        start = (now - timedelta(days=day)).replace(hour=15, minute=0, second=0, microsecond=0)
        for item in items:
            sets = item.sets or 1
            reps = max(4, (item.target_reps or 10) - 1 - day // 4)
            db.add(ExerciseResult(
                patient_id=patient.id, plan_item_id=item.id, exercise_id=item.exercise_id, kind="reps", mode="manual",
                target=prescription_snapshot(item), sides=[{"side": None, "reps": reps * sets, "seconds": 40 * sets}],
                stopped_early=False, feeling="just_right" if day % 2 else "easy",
                started_at=start, ended_at=start + timedelta(seconds=40 * sets), created_at=start + timedelta(minutes=1)))
            start += timedelta(minutes=item.minutes or 3)


def seed_users(db, spec, now=None):
    """Add the app side of demo accounts whose Cognito users exist (committed). Safe to run again: a user
    whose sub is already in MoveMint is left as it is.

    spec: {"clinic": "<name>" (made if missing) or "clinicId": "<id>",
           "users": [{"sub", "email", "firstName", "role": head|clinician|patient,
                      patients only: "birthYear", "clinician": "<email of their main clinician>" (default:
                      the first head), "plan": [...] (default DEFAULT_PLAN), "baselines": true (approved
                      in person, so camera exercises can be done at home without recording one first),
                      "resultsDays": 14 (tap-to-count results on each of the last N days, 0 for none)}]}
    Clinicians are listed before the patients who name them. Returns {"clinicId", "added", "skipped"}."""
    now = now or datetime.now(timezone.utc)
    users = spec.get("users") or []
    for user in users:
        if user.get("role") not in ROLES or not user.get("sub") or not user.get("firstName"):
            raise ValueError(f"each user needs sub, firstName and a role in {ROLES}: {user}")
    if spec.get("clinicId"):
        clinic = db.get(Clinic, uuid.UUID(str(spec["clinicId"])))
        if clinic is None:
            raise ValueError("No clinic with that clinicId (see list-clinics).")
    else:
        name = (spec.get("clinic") or "").strip()
        if not name:
            raise ValueError("Give clinic (a name) or clinicId.")
        clinic = db.scalar(select(Clinic).where(Clinic.name == name))
        if clinic is None:
            clinic = Clinic(name=name)
            db.add(clinic)
            db.flush()
    by_email, added, skipped = {}, [], []
    for user in sorted(users, key=lambda u: ROLES.index(u["role"])):  # heads, then clinicians, then patients
        existing = db.scalar(select(User).where(User.cognito_sub == user["sub"]))
        if existing is not None:
            by_email[(user.get("email") or "").lower()] = existing
            skipped.append(user["firstName"])
            continue
        if user["role"] in ("head", "clinician"):
            row = User(role="clinician", first_name=user["firstName"], cognito_sub=user["sub"],
                       alert_email=user.get("email"))
            db.add(row)
            db.flush()
            db.add(ClinicMember(clinic_id=clinic.id, user_id=row.id, role=user["role"]))
            record(db, None, "clinician.added", clinicianId=str(row.id), role=user["role"], via="seed-users")
        else:
            lead = by_email.get((user.get("clinician") or "").lower()) or db.scalar(
                select(User).join(ClinicMember, ClinicMember.user_id == User.id)
                .where(ClinicMember.clinic_id == clinic.id, ClinicMember.role == "head",
                       ClinicMember.removed_at.is_(None)))
            if lead is None:
                raise ValueError(f"{user['firstName']}: no clinician to look after them; add a head first.")
            row = User(role="patient", first_name=user["firstName"], cognito_sub=user["sub"],
                       participant_id=new_participant_id())
            db.add(row)
            db.flush()
            details = Patient(user_id=row.id, birth_year=user.get("birthYear", 1950),
                              emergency_contact_name="Daniel", emergency_contact_phone="416-555-0142",  # fictional
                              emergency_contact_relationship="Son")
            db.add(details)
            db.flush()
            set_main_clinician(db, details, lead.id)
            days = user.get("resultsDays", 14)
            items = _plan_items(row, user.get("plan") or DEFAULT_PLAN, (now - timedelta(days=days)).date())
            db.add_all(items)
            if user.get("baselines", True):  # as seed.py's dev data: introduced before the app
                db.add_all(Baseline(patient_id=row.id, exercise_id=item.exercise_id, method="carried_over",
                                    note="Demo account: introduced before the app", approved_by=lead.id,
                                    approved_at=now) for item in items)
            db.flush()
            _demo_results(db, row, days, now)
            record(db, None, "account.created", row.id, via="seed-users")
        by_email[(user.get("email") or "").lower()] = row
        added.append(user["firstName"])
    db.commit()
    return {"clinicId": str(clinic.id), "added": added, "skipped": skipped}


# ------------------------------------------------------------------------------------------------ removal

def relink_users(db, spec):
    """After a restore into a new Cognito pool: point each user at their new login (committed, all or none).

    spec: {"users": [{"oldSub", "newSub"}]}, made by infra/scripts/demo_users.py relink from the export taken
    before teardown. Cognito can't keep a sub, so the email is the link between old and new logins."""
    pairs = [(p.get("oldSub"), p.get("newSub")) for p in spec.get("users") or []]
    if not pairs or not all(old and new for old, new in pairs):
        raise ValueError('List users as [{"oldSub", "newSub"}].')
    if len({new for _, new in pairs}) != len(pairs):
        raise ValueError("Two users can't share one login.")
    news = {new for _, new in pairs}
    olds = {old for old, _ in pairs}
    # A new sub already held by someone who isn't being moved off it would make two users share a login.
    taken = db.scalars(select(User.cognito_sub).where(User.cognito_sub.in_(news - olds))).all()
    if taken:
        raise ValueError(f"Already linked to another user: {', '.join(sorted(taken))}")
    users = {u.cognito_sub: u for u in db.scalars(select(User).where(User.cognito_sub.in_(olds)))}
    # Two steps, so swapping subs between users never trips the unique constraint halfway.
    for user in users.values():
        user.cognito_sub = None
    db.flush()
    for old, new in pairs:
        if old in users:
            users[old].cognito_sub = new
    for old in users:
        record(db, None, "user.relinked", userId=str(users[old].id))
    db.commit()
    # Users still on an old-pool login (made-up demo/dev subs never had one).
    left = db.scalars(select(User.cognito_sub).where(User.cognito_sub.is_not(None), User.cognito_sub.not_in(news),
                                                     User.cognito_sub.not_like("demo-%"),
                                                     User.cognito_sub.not_like("dev-%"))).all()
    return {"relinked": len(users), "notFound": sorted(olds - users.keys()), "notInExport": sorted(left)}


def remove_user(db, sub, processor=None):
    """Remove the user with this Cognito sub (committed). Returns what was done; raises ValueError when they
    can't be removed yet (a clinic's last head, or a clinician who is still someone's main clinician)."""
    from .lifecycle import delete_patient
    user = db.scalar(select(User).where(User.cognito_sub == sub))
    if user is None:
        raise ValueError("No MoveMint user has that Cognito sub (they may never have signed in).")
    if user.role == "patient":
        delete_patient(db, user, processor, actor=None)
        return {"removed": "patient", "firstName": user.first_name}
    member = membership(db, user)
    if member is not None and member.role == "head":
        heads = db.scalar(select(func.count()).select_from(ClinicMember).where(
            ClinicMember.clinic_id == member.clinic_id, ClinicMember.role == "head", ClinicMember.removed_at.is_(None)))
        if heads == 1:
            raise ValueError("They are the clinic's only head: make someone else head first (in the app).")
    patients = list(db.scalars(select(CareTeamMember.patient_id)
                               .where(CareTeamMember.clinician_id == user.id, CareTeamMember.is_main)))
    if patients:
        raise ValueError(f"They are the main clinician of {len(patients)} patient(s): move them to a colleague "
                         "first (Patient page > Care team), or remove those patients.")
    at = datetime.now(timezone.utc)
    for row in list(db.scalars(select(CareTeamMember).where(CareTeamMember.clinician_id == user.id))):
        record(db, None, "care_team.removed", row.patient_id, clinicianId=str(user.id))
        db.delete(row)
    db.execute(update(ReferralCode).where(ReferralCode.clinician_id == user.id, ReferralCode.redeemed_at.is_(None),
                                          ReferralCode.expires_at > at).values(expires_at=at, invite_email=None))
    db.execute(update(ClinicianInvite).where(ClinicianInvite.invited_by == user.id,
                                             ClinicianInvite.accepted_at.is_(None),
                                             ClinicianInvite.cancelled_at.is_(None))
               .values(cancelled_at=at, email=None))
    if member is not None:
        member.removed_at = at
    # Unlinked from their login (demo_users.py deletes it in Cognito); their notes and approvals keep their name.
    user.cognito_sub, user.alert_email = None, None
    record(db, None, "clinician.removed", clinicianId=str(user.id), via="remove-user")
    db.commit()
    return {"removed": "clinician", "firstName": user.first_name}
