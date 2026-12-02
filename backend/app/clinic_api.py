"""The clinic's team and each patient's care team (docs/backend-handover.md, Clinics and care teams).

Patients:
  GET  /api/me/care-team                        their care team by first name, main clinician first
Any clinician in the clinic:
  GET  /api/clinic                              {id, name, myRole}
  GET  /api/patients/{id}/care-team             who is on the patient's care team (needs view access)
Heads of the clinic:
  GET  /api/clinic/members                      everyone in the clinic, with how many patients they look after
  PATCH /api/clinic/members/{userId}            {role}: make someone a head or a clinician
  POST /api/clinic/members/{userId}/remove      {reassign: {patientId: newMainClinicianId}}
  PUT  /api/patients/{id}/care-team             [{clinicianId, access, isMain}]: the whole care team
  POST /api/patients/{id}/care-team/me          add themselves with full access (needed to change anything)

A clinic always has at least one head. Removing someone needs a new main clinician for each patient they're
main clinician for; it takes them off every care team, expires their unused referral codes and cancels the
invitations they sent. The membership is marked removed, not deleted, so their notes and approvals keep
their name. Removal is a POST, not a DELETE with a body, because some proxies drop DELETE bodies.

Every care-team change is in the patient's own history (audit events with their patient id), not emailed.
"""

from http import HTTPStatus
from typing import Literal
import uuid

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select, update

from .core import clock
from .core.clock import as_utc
from .core.schemas import CamelModel
from .access import clinic_of_patient, membership, patient_for, require_head, set_main_clinician
from .audit import record
from .deps import ApiError, get_db, require_clinician, require_patient
from .models import CareTeamMember, Clinic, ClinicMember, ClinicianInvite, Patient, ReferralCode, User

router = APIRouter(prefix="/api")


class RoleIn(CamelModel):
    role: Literal["head", "clinician"]


class RemoveIn(CamelModel):
    reassign: dict[uuid.UUID, uuid.UUID] = Field(default_factory=dict)


class CareTeamMemberIn(CamelModel):
    clinician_id: uuid.UUID
    access: Literal["full", "view"]
    is_main: bool = False


def _active_members(db, clinic_id):
    return list(db.scalars(select(ClinicMember).where(ClinicMember.clinic_id == clinic_id,
                                                      ClinicMember.removed_at.is_(None))))


def _member_of(db, clinic_id, user_id):
    """The active membership of user_id in clinic_id, else 404 (people in other clinics don't exist here)."""
    found = db.scalar(select(ClinicMember).where(ClinicMember.clinic_id == clinic_id, ClinicMember.user_id == user_id,
                                                 ClinicMember.removed_at.is_(None)))
    if found is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such clinician in this clinic.", "not_found")
    return found


def _heads(db, clinic_id):
    return db.scalar(select(func.count()).select_from(ClinicMember).where(
        ClinicMember.clinic_id == clinic_id, ClinicMember.role == "head", ClinicMember.removed_at.is_(None)))


def _main_patients(db, user_id):
    return list(db.scalars(select(CareTeamMember.patient_id)
                           .where(CareTeamMember.clinician_id == user_id, CareTeamMember.is_main)))


def care_team_view(db, patient_id):
    rows = db.execute(select(CareTeamMember, User).join(User, User.id == CareTeamMember.clinician_id)
                      .where(CareTeamMember.patient_id == patient_id)
                      .order_by(CareTeamMember.is_main.desc(), User.first_name)).all()
    return [{"clinicianId": str(user.id), "firstName": user.first_name, "access": member.access,
             "isMain": member.is_main, "addedAt": as_utc(member.added_at)} for member, user in rows]


# --------------------------------------------------------------------------------------------- the clinic

@router.get("/me/care-team")
def my_care_team(user=Depends(require_patient), db=Depends(get_db)):
    """Who looks after the patient, by first name only: being open about who can see their information."""
    return [{"firstName": m["firstName"], "isMain": m["isMain"]} for m in care_team_view(db, user.id)]


@router.get("/clinic")
def my_clinic(clinician=Depends(require_clinician), db=Depends(get_db)):
    mine = membership(db, clinician)
    clinic = db.get(Clinic, mine.clinic_id)
    return {"id": str(clinic.id), "name": clinic.name, "myRole": mine.role}


@router.get("/clinic/members")
def list_members(head=Depends(require_head), db=Depends(get_db)):
    _, mine = head
    members = _active_members(db, mine.clinic_id)
    ids = [m.user_id for m in members]
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))}
    counts = {}
    for clinician_id, is_main in db.execute(select(CareTeamMember.clinician_id, CareTeamMember.is_main)
                                            .where(CareTeamMember.clinician_id.in_(ids))):
        main, total = counts.get(clinician_id, (0, 0))
        counts[clinician_id] = (main + is_main, total + 1)
    rows = [{"id": str(m.user_id), "firstName": users[m.user_id].first_name, "role": m.role,
             "joinedAt": as_utc(m.joined_at), "mainPatients": counts.get(m.user_id, (0, 0))[0],
             "totalPatients": counts.get(m.user_id, (0, 0))[1]} for m in members]
    return sorted(rows, key=lambda r: (r["role"] != "head", r["firstName"].lower()))


@router.patch("/clinic/members/{user_id}")
def change_role(user_id: uuid.UUID, body: RoleIn, head=Depends(require_head), db=Depends(get_db)):
    user, mine = head
    member = _member_of(db, mine.clinic_id, user_id)
    if member.role == body.role:
        return {"id": str(user_id), "role": member.role}
    if member.role == "head" and _heads(db, mine.clinic_id) == 1:
        raise ApiError(HTTPStatus.CONFLICT, "A clinic needs at least one head. Make someone else a head first.",
                       "last_head")
    previous, member.role = member.role, body.role
    record(db, user, "clinician.role_changed", clinicianId=str(user_id), previous=previous, role=body.role)
    db.commit()
    return {"id": str(user_id), "role": member.role}


@router.post("/clinic/members/{user_id}/remove")
def remove_member(user_id: uuid.UUID, body: RemoveIn = RemoveIn(), head=Depends(require_head), db=Depends(get_db)):
    user, mine = head
    member = _member_of(db, mine.clinic_id, user_id)
    if member.role == "head" and _heads(db, mine.clinic_id) == 1:
        raise ApiError(HTTPStatus.CONFLICT, "A clinic needs at least one head. Make someone else a head first.",
                       "last_head")
    theirs = _main_patients(db, user_id)
    missing = [str(p) for p in theirs if p not in body.reassign]
    if missing:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Choose a new main clinician for each of their patients.",
                       "reassign_needed", extra={"patientIds": missing})
    if set(body.reassign) - set(theirs):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Only their own patients can be reassigned here.", "not_their_patient")
    for new_main in set(body.reassign.values()):
        if new_main == user_id:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Choose someone staying in the clinic.", "unknown_clinician")
        try:
            _member_of(db, mine.clinic_id, new_main)
        except ApiError:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Choose someone in this clinic.", "unknown_clinician") from None

    for patient_id, new_main in body.reassign.items():
        set_main_clinician(db, db.get(Patient, patient_id), new_main, added_by=user.id)
        record(db, user, "care_team.main_changed", patient_id, fromClinicianId=str(user_id),
               toClinicianId=str(new_main))
    for row in list(db.scalars(select(CareTeamMember).where(CareTeamMember.clinician_id == user_id))):
        record(db, user, "care_team.removed", row.patient_id, clinicianId=str(user_id))
        db.delete(row)
    at = clock.utcnow()
    expired = db.execute(update(ReferralCode)
                         .where(ReferralCode.clinician_id == user_id, ReferralCode.redeemed_at.is_(None),
                                ReferralCode.expires_at > at)
                         .values(expires_at=at, invite_email=None)).rowcount or 0
    cancelled = db.execute(update(ClinicianInvite)
                           .where(ClinicianInvite.invited_by == user_id, ClinicianInvite.accepted_at.is_(None),
                                  ClinicianInvite.cancelled_at.is_(None))
                           .values(cancelled_at=at, email=None)).rowcount or 0
    member.removed_at = at
    record(db, user, "clinician.removed", clinicianId=str(user_id), patientsReassigned=len(body.reassign),
           codesExpired=expired, invitesCancelled=cancelled)
    db.commit()
    return {"id": str(user_id), "removedAt": as_utc(at), "patientsReassigned": len(body.reassign),
            "codesExpired": expired, "invitesCancelled": cancelled}


# -------------------------------------------------------------------------------------------- care teams

@router.get("/patients/{patient_id}/care-team")
def get_care_team(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "view")
    return care_team_view(db, user.id)


def _head_patient(db, head, patient_id):
    """The patient (user, row), for a head of their clinic; 404 otherwise."""
    user, mine = head
    found, row = patient_for(db, user, patient_id, "view")
    if clinic_of_patient(db, found.id) != mine.clinic_id:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such patient.", "not_found")
    return found, row


@router.put("/patients/{patient_id}/care-team")
def set_care_team(patient_id: uuid.UUID, body: list[CareTeamMemberIn], head=Depends(require_head),
                  db=Depends(get_db)):
    actor, mine = head
    user, patient = _head_patient(db, head, patient_id)
    ids = [m.clinician_id for m in body]
    if not body or len(set(ids)) != len(ids):
        raise ApiError(HTTPStatus.BAD_REQUEST, "List each clinician once.", "invalid_care_team")
    mains = [m for m in body if m.is_main]
    if len(mains) != 1:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Choose exactly one main clinician.", "one_main_needed")
    if mains[0].access != "full":
        raise ApiError(HTTPStatus.BAD_REQUEST, "The main clinician needs full access.", "main_needs_full_access")
    active = {m.user_id for m in _active_members(db, mine.clinic_id)}
    if set(ids) - active:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Everyone on the care team must be in this clinic.", "unknown_clinician")

    current = {row.clinician_id: row for row in db.scalars(
        select(CareTeamMember).where(CareTeamMember.patient_id == user.id))}
    old_main = next((cid for cid, row in current.items() if row.is_main), None)
    wanted = {m.clinician_id: m for m in body}
    for clinician_id, row in current.items():  # clear main first: one main at a time, even mid-change
        if row.is_main and clinician_id != mains[0].clinician_id:
            row.is_main = False
    db.flush()
    for clinician_id, row in list(current.items()):
        if clinician_id not in wanted:
            db.delete(row)
            record(db, actor, "care_team.removed", user.id, clinicianId=str(clinician_id))
    db.flush()
    for clinician_id, want in wanted.items():
        row = current.get(clinician_id)
        if row is None:
            db.add(CareTeamMember(patient_id=user.id, clinician_id=clinician_id, access=want.access,
                                  is_main=want.is_main, added_by=actor.id, added_at=clock.utcnow()))
            record(db, actor, "care_team.added", user.id, clinicianId=str(clinician_id), access=want.access)
        elif row.access != want.access or row.is_main != want.is_main:
            if row.access != want.access:
                record(db, actor, "care_team.access_changed", user.id, clinicianId=str(clinician_id),
                       previous=row.access, access=want.access)
            row.access, row.is_main = want.access, want.is_main
    if old_main != mains[0].clinician_id:
        record(db, actor, "care_team.main_changed", user.id,
               fromClinicianId=str(old_main) if old_main else None, toClinicianId=str(mains[0].clinician_id))
    patient.clinician_id = mains[0].clinician_id  # kept equal to the main clinician (access.py)
    db.commit()
    return care_team_view(db, user.id)


@router.post("/patients/{patient_id}/care-team/me")
def join_care_team(patient_id: uuid.UUID, head=Depends(require_head), db=Depends(get_db)):
    """A head adds themselves with full access, so they can change the patient's care."""
    actor, _ = head
    user, _ = _head_patient(db, head, patient_id)
    row = db.get(CareTeamMember, (user.id, actor.id))
    if row is None:
        db.add(CareTeamMember(patient_id=user.id, clinician_id=actor.id, access="full", added_by=actor.id,
                              added_at=clock.utcnow()))
        record(db, actor, "care_team.added", user.id, clinicianId=str(actor.id), access="full")
    elif row.access != "full":
        record(db, actor, "care_team.access_changed", user.id, clinicianId=str(actor.id), previous=row.access,
               access="full")
        row.access = "full"
    db.commit()
    return care_team_view(db, user.id)
