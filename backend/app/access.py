"""Which patients a clinician can reach, and what they can do there (docs/backend-handover.md, Clinics and
care teams). Every clinician endpoint that takes a patient goes through patient_for.

  view   read the patient's record: on their care team, or a head of their clinic
  note   add a note: on their care team (full or view access)
  edit   anything that changes their care (plan, baselines, status, acknowledging unwell, transfer):
         on their care team with full access

A patient the clinician can't view is a 404, so the API doesn't reveal who exists. One they can view
but not change is a 403 saying why (view-only access, or a head not on the care team).

A patient's clinic is their main clinician's clinic. While patients.clinician_id still exists it is kept
equal to the main clinician: change the main clinician only through set_main_clinician or
replace_care_team.
"""

from http import HTTPStatus

from fastapi import Depends
from sqlalchemy import delete, select

from .deps import ApiError, get_db, require_clinician
from .models import CareTeamMember, ClinicMember, Patient, User

NEEDS = ("view", "note", "edit")


def membership(db, user):
    """The user's active clinic_members row, or None."""
    return db.scalar(select(ClinicMember).where(ClinicMember.user_id == user.id, ClinicMember.removed_at.is_(None)))


def require_head(clinician=Depends(require_clinician), db=Depends(get_db)):
    """A head of their clinic (FastAPI dependency); returns (user, membership)."""
    mine = membership(db, clinician)
    if mine.role != "head":
        raise ApiError(HTTPStatus.FORBIDDEN, "Only a head of the clinic can do this.", "not_head")
    return clinician, mine


def clinic_of_patient(db, patient_id):
    """The clinic id of the patient's main clinician (active members only), or None."""
    return db.scalar(select(ClinicMember.clinic_id)
                     .join(CareTeamMember, CareTeamMember.clinician_id == ClinicMember.user_id)
                     .where(CareTeamMember.patient_id == patient_id, CareTeamMember.is_main,
                            ClinicMember.removed_at.is_(None)))


def access_for(db, clinician, patient_id):
    """"full" or "view" for a care-team member, "head" for a head of the patient's clinic who isn't on
    the care team, else None (can't see them)."""
    member = db.get(CareTeamMember, (patient_id, clinician.id))
    if member is not None:
        return member.access
    mine = membership(db, clinician)
    if mine is not None and mine.role == "head" and clinic_of_patient(db, patient_id) == mine.clinic_id:
        return "head"
    return None


def patient_for(db, clinician, patient_id, need):
    """(user, patients row) if this clinician may do `need` for the patient; else 404 or 403."""
    assert need in NEEDS, need
    row = db.get(Patient, patient_id)
    user = db.get(User, patient_id) if row else None
    access = access_for(db, clinician, patient_id) if user else None
    if access is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such patient.", "not_found")
    if need == "view":
        return user, row
    if access == "head":
        raise ApiError(HTTPStatus.FORBIDDEN, "Add yourself to this patient's care team first.", "not_on_care_team")
    if need == "edit" and access != "full":
        raise ApiError(HTTPStatus.FORBIDDEN, "You have view-only access to this patient.", "view_only")
    return user, row


def visible_patients(db, clinician):
    """{patient id: access} for every patient this clinician can view (access as in access_for)."""
    visible = dict(db.execute(select(CareTeamMember.patient_id, CareTeamMember.access)
                              .where(CareTeamMember.clinician_id == clinician.id)).all())
    mine = membership(db, clinician)
    if mine is not None and mine.role == "head":
        clinic_patients = db.scalars(
            select(CareTeamMember.patient_id)
            .join(ClinicMember, ClinicMember.user_id == CareTeamMember.clinician_id)
            .where(CareTeamMember.is_main, ClinicMember.clinic_id == mine.clinic_id,
                   ClinicMember.removed_at.is_(None)))
        for patient_id in clinic_patients:
            visible.setdefault(patient_id, "head")
    return visible


def main_clinician_id(db, patient_id):
    return db.scalar(select(CareTeamMember.clinician_id)
                     .where(CareTeamMember.patient_id == patient_id, CareTeamMember.is_main))


def set_main_clinician(db, patient, clinician_id, added_by=None):
    """Make clinician_id the patient's main clinician (full access). The old main clinician leaves the
    care team; everyone else stays."""
    old = main_clinician_id(db, patient.user_id)
    if old == clinician_id:
        return
    if old is not None:
        db.execute(delete(CareTeamMember).where(CareTeamMember.patient_id == patient.user_id,
                                                CareTeamMember.clinician_id == old))
        db.flush()  # the one-main index must see the old main gone before the new one is set
    member = db.get(CareTeamMember, (patient.user_id, clinician_id))
    if member is None:
        db.add(CareTeamMember(patient_id=patient.user_id, clinician_id=clinician_id, access="full", is_main=True,
                              added_by=added_by))
    else:
        member.access, member.is_main = "full", True
    patient.clinician_id = clinician_id
    db.flush()


def replace_care_team(db, patient, clinician_id, added_by=None):
    """A care team of just clinician_id, as main: a patient joining a clinician with a new referral code.
    Their old care team, and so their old clinic, loses access."""
    db.execute(delete(CareTeamMember).where(CareTeamMember.patient_id == patient.user_id))
    db.flush()
    db.add(CareTeamMember(patient_id=patient.user_id, clinician_id=clinician_id, access="full", is_main=True,
                          added_by=added_by))
    patient.clinician_id = clinician_id
    db.flush()
