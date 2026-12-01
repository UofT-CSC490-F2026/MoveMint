"""Year of birth: asked at sign-up (accounts.py), and changeable afterwards, so patients who joined
before it was asked can add it and a mistake can be fixed.

  GET /api/me/birth-year                 patient: {birthYear, age}
  PUT /api/me/birth-year                 patient: {birthYear} add or change their own
  PUT /api/patients/{id}/birth-year      clinician: {birthYear} for one of their own patients

Only the year is kept (clinicians see the age to within a year), and each change is audit-logged on
the patient's record, so the patient sees who changed it.
"""

from http import HTTPStatus
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import Field

from .core import clock
from .core.schemas import CamelModel
from .audit import record
from .deps import ApiError, get_db, require_clinician
from .patient_api import get_patient

router = APIRouter(prefix="/api")

# Adults only, and nobody older than this: anything else is almost certainly a typo.
MIN_AGE, MAX_AGE = 18, 120


def check_birth_year(birth_year, now):
    """Raise a plain 400 (invalid_birth_year) unless the age it gives is 18 to 120."""
    age = now.year - birth_year
    if not MIN_AGE <= age <= MAX_AGE:  # birthday not yet this year: a year off at most
        message = ("MoveMint is for adults. Check the year, or ask your care team." if age < MIN_AGE
                   else "Check the year you were born. It looks like 1948.")
        raise ApiError(HTTPStatus.BAD_REQUEST, message, "invalid_birth_year")


def age(patient, now):
    """Their age this year, from the year of birth only (so up to one more than it is until their
    birthday: show it as "about"), or None without one."""
    if patient.birth_year is None:
        return None
    return now.astimezone(ZoneInfo(patient.timezone)).year - patient.birth_year


def birth_year_view(patient, now):
    return {"birthYear": patient.birth_year, "age": age(patient, now)}


class BirthYearIn(CamelModel):
    birth_year: int = Field(ge=1900, le=2100)


def change(db, actor, user, patient, birth_year):
    now = clock.utcnow()
    check_birth_year(birth_year, now)
    if birth_year != patient.birth_year:
        record(db, actor, "birth_year.changed", user.id, previous=patient.birth_year, birthYear=birth_year)
        patient.birth_year = birth_year
        db.commit()
    return birth_year_view(patient, now)


@router.get("/me/birth-year")
def get_my_birth_year(context=Depends(get_patient)):
    return birth_year_view(context[1], clock.utcnow())


@router.put("/me/birth-year")
def set_my_birth_year(body: BirthYearIn, context=Depends(get_patient), db=Depends(get_db)):
    user, patient = context
    return change(db, user, user, patient, body.birth_year)


@router.put("/patients/{patient_id}/birth-year")
def set_patient_birth_year(patient_id: uuid.UUID, body: BirthYearIn, clinician=Depends(require_clinician),
                           db=Depends(get_db)):
    from .access import patient_for  # here to avoid an import cycle

    user, patient = patient_for(db, clinician, patient_id, "edit")
    return change(db, clinician, user, patient, body.birth_year)
