"""Fictional registration and verified profile changes. Reuse the session cursor."""
import re
from datetime import date
from secrets import randbelow
from typing import Optional

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


def clinic_id(patient_id):
    # Give the caller a short ID without breaking foreign keys on old visits.
    return "CC-" + patient_id.removeprefix("pat_").zfill(6)


def database_id(value):
    # Both CC-000005 and the original pat_005 identify the same chart.
    value = value.strip()
    if re.fullmatch(r"CC-[0-9]{6}", value, re.I):
        return f"pat_{int(value[3:]):03d}"
    return value


def demo_phone(value):
    digits = re.sub(r"[ ()-]", "", value)
    if not re.fullmatch(r"20255501[0-9]{2}", digits):
        raise ValueError("Use a fictional 202-555-01xx phone number.")
    return "202-555-" + digits[-4:]


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)


class Identity(Fields):
    first_name: str
    last_name: str
    date_of_birth: date
    phone: str

    @field_validator("phone")
    @classmethod
    def normalize(cls, value):
        return demo_phone(value)

    @field_validator("first_name", "last_name")
    @classmethod
    def clean_name(cls, value):
        if not any(c.isalpha() for c in value):
            raise ValueError("Enter a name.")
        return " ".join(value.split())


class Contact(Fields):
    name: str
    relationship: str
    phone: str

    @field_validator("phone")
    @classmethod
    def normalize(cls, value):
        return demo_phone(value)


class Profile(Fields):
    phone: str
    email: str = Field(pattern=r"^[A-Za-z0-9._+-]+@example\.com$")
    address: str = Field(pattern=r"^.+, Larkhaven, ZZ 00000$")
    emergency_contact: Contact
    preferred_language: str
    interpreter_required: StrictBool
    accessibility_needs: list[str]
    insurance_plan_id: str
    insurance_id: str = Field(pattern=r"^FAKE-[A-F]-[0-9]{8}$")

    @field_validator("phone")
    @classmethod
    def normalize(cls, value):
        return demo_phone(value)


class Intake(Fields):
    identity: Identity
    profile: Profile
    primary_body_part: str
    allergies: list[str]
    medicines: list[str]
    medical_history: list[str]
    guardian: Optional[Identity] = None


def age_policy(clinic, person):
    today = clinic.now.date()
    dob = person.date_of_birth
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return clinic.engine.check_age(years)


def search_patient(cursor, person, *, require_guardian_link=False):
    # Search by name and birthday even if the caller changed phone numbers.
    # A shared phone on its own is not a match. Never display candidate names.
    cursor.execute("""
        SELECT id, date_of_birth, phone, guardian_patient_id,
               lower(first_name) = lower(%s) AND lower(last_name) = lower(%s) AS same_name
        FROM patients
        WHERE (lower(first_name) = lower(%s) AND lower(last_name) = lower(%s))
           OR (date_of_birth = %s AND phone = %s)
    """, (person.first_name, person.last_name, person.first_name, person.last_name,
          person.date_of_birth, person.phone))
    rows = cursor.fetchall()
    if not rows:
        return None
    if (len(rows) != 1 or not rows[0]["same_name"] or rows[0]["phone"] != person.phone
            or rows[0]["date_of_birth"] != person.date_of_birth):
        raise PermissionError("Possible existing record. Ask the front desk to verify before registering.")
    if require_guardian_link and rows[0]["guardian_patient_id"] is None:
        raise PermissionError("Please contact front desk staff for guardian verification.")
    return rows[0]["id"]


def guardian_details(clinic, person, guardian):
    # A guardian must be an existing adult in the fictional demo.
    policy = age_policy(clinic, person)
    if policy["decision"] == "adult":
        if guardian:
            raise ValueError("Adult registration uses the patient's own details.")
        return None, None
    if not guardian or age_policy(clinic, guardian)["decision"] != "adult":
        raise PermissionError("An adult guardian must participate.")
    gid = search_patient(clinic.cursor, guardian)
    if not gid:
        raise PermissionError("Guardian needs front desk verification.")
    return gid, guardian.date_of_birth


def identify_by_name(clinic, person, guardian=None):
    # Clear the previous identity even if this search fails.
    clinic.sign_out()
    minor = age_policy(clinic, person)["decision"] == "minor"
    pid = search_patient(clinic.cursor, person, require_guardian_link=minor)
    if not pid:
        return False
    gid, dob = guardian_details(clinic, person, guardian)
    clinic.verify(pid, person.date_of_birth, person.phone, gid, dob)
    return True


def visit_summary(clinic):
    # Skip cancelled and missed visits. A body part is not a diagnosis.
    clinic.require_verified()
    clinic.cursor.execute("""
        SELECT p.last_visit_date, v.starts_at, v.body_part, v.visit_type, v.provider
        FROM patients p
        LEFT JOIN LATERAL (
            SELECT s.starts_at, a.body_part, a.visit_type, d.name AS provider
            FROM appointments a JOIN slots s ON a.slot_id=s.id
            JOIN providers d ON d.id=a.provider_id
            WHERE a.patient_id=p.id AND a.status='completed' AND s.starts_at <= %s
            ORDER BY s.starts_at DESC, a.id DESC LIMIT 1
        ) v ON true WHERE p.id=%s
    """, (clinic.now, clinic.patient_id))
    row = clinic.cursor.fetchone()
    last = row["starts_at"].astimezone(clinic.engine.zone).date() if row["starts_at"] else row["last_visit_date"]
    return dict(clinic_id=clinic_id(clinic.patient_id), last_visit=last,
                body_part=row["body_part"], visit_type=row["visit_type"], provider=row["provider"],
                classification=clinic.engine.classify_patient(last, clinic.now.date()))


def _check_plan(cursor, profile, patient_id=None):
    # The member number is unique even if a family shares one policy.
    cursor.execute("SELECT id FROM insurance_plans WHERE id=%s", (profile.insurance_plan_id,))
    if not cursor.fetchone() or profile.insurance_plan_id != "ins_" + profile.insurance_id[5].lower():
        raise ValueError("Check the plan and fictional member number.")
    cursor.execute("SELECT id FROM patients WHERE insurance_id=%s AND id IS DISTINCT FROM %s",
                   (profile.insurance_id, patient_id))
    if cursor.fetchone():
        raise ValueError("Possible duplicate member. Ask the front desk to verify.")


def _new_id(cursor):
    # Reserve a six-digit number outside the original three-digit seed range.
    while True:
        pid = "pat_" + str(100000 + randbelow(900000))
        cursor.execute("SELECT 1 FROM patients WHERE id=%s", (pid,))
        if not cursor.fetchone():
            return pid


def register(clinic, intake, *, confirmed=False):
    clinic.sign_out()
    person, profile = intake.identity, intake.profile
    policy = age_policy(clinic, person)
    if policy.get("booking_allowed") is False:
        raise PermissionError(policy["referral_target"])
    if profile.phone != person.phone:
        raise ValueError("The phone must match the lookup.")
    if confirmed is not True:
        raise PermissionError("Registration requires confirmation.")

    cursor = clinic.cursor
    with cursor.connection.transaction():
        # In this small demo, serialize registrations so two callers cannot
        # both pass the duplicate check for the same person at the same time.
        cursor.execute("LOCK TABLE patients IN SHARE ROW EXCLUSIVE MODE")
        if search_patient(cursor, person):
            raise ValueError("Use the existing record.")
        _check_plan(cursor, profile)
        gid, guardian_dob = guardian_details(clinic, person, intake.guardian)
        pid = _new_id(cursor)
        policy_id = "FAKE-POL-" + pid[4:]
        guardian_name = None
        if gid:
            cursor.execute("SELECT first_name,last_name,insurance_plan_id,policy_id FROM patients WHERE id=%s", (gid,))
            adult = cursor.fetchone()
            if adult["insurance_plan_id"] != profile.insurance_plan_id or intake.guardian.phone != profile.phone:
                raise ValueError("Separate guardian plans or contacts require front desk review.")
            guardian_name = adult["first_name"] + " " + adult["last_name"]
            policy_id = adult["policy_id"]

        # Coverage is pending until checked. The caller cannot grant active status.
        # Reported medicines go in the history, not the clinic prescription list.
        cursor.execute("""
            INSERT INTO patients (
                id, first_name, last_name, date_of_birth, phone, email, address,
                insurance_id, primary_body_part, guardian_patient_id, guardian_name,
                subscriber_patient_id, emergency_contact, preferred_language,
                interpreter_required, accessibility_needs, policy_id, eligibility_checked_on,
                eligibility_status, insurance_plan_id, allergies, medicines, medical_history
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s,%s,%s,%s)
        """, (pid, person.first_name, person.last_name, person.date_of_birth, profile.phone,
              profile.email, profile.address, profile.insurance_id, intake.primary_body_part,
              gid, guardian_name, gid or pid, Jsonb(profile.emergency_contact.model_dump()),
              profile.preferred_language, profile.interpreter_required, profile.accessibility_needs,
              policy_id, clinic.now.date(), profile.insurance_plan_id,
              Jsonb([{"substance":v} for v in intake.allergies]),
              Jsonb([{"name":v} for v in intake.medicines]),
              Jsonb([{"condition":v,"status":"reported"} for v in intake.medical_history])))
        clinic.verify(pid, person.date_of_birth, person.phone, gid, guardian_dob)
    return clinic_id(pid)


def read_profile(clinic):
    # Only these fields are editable. Identity, visits and clinical records stay intact.
    clinic.require_verified()
    clinic.cursor.execute("""
        SELECT phone, email, address, emergency_contact, preferred_language,
               interpreter_required, accessibility_needs, insurance_plan_id, insurance_id
        FROM patients WHERE id=%s
    """, (clinic.patient_id,))
    return Profile.model_validate(clinic.cursor.fetchone())


def update_profile(clinic, before, after, *, confirmed=False):
    if confirmed is not True:
        raise PermissionError("Profile changes require confirmation.")
    clinic.require_verified()
    cursor = clinic.cursor
    pid = clinic.patient_id
    with cursor.connection.transaction():
        cursor.execute("SELECT id FROM patients WHERE id=%s FOR UPDATE", (pid,))
        if read_profile(clinic) != before:
            raise ValueError("Profile changed. Review the current details first.")
        new_plan = (before.insurance_plan_id, before.insurance_id) != (after.insurance_plan_id, after.insurance_id)
        if new_plan or before.phone != after.phone:
            # Do not silently change a family plan or shared verification phone.
            cursor.execute("""SELECT 1 FROM patients WHERE
                (id=%s AND guardian_patient_id IS NOT NULL) OR guardian_patient_id=%s LIMIT 1""", (pid,pid))
            if cursor.fetchone():
                raise ValueError("Shared family phone or plan changes require front desk review.")
        if new_plan:
            _check_plan(cursor, after, pid)
        cursor.execute("""
            UPDATE patients SET phone=%s, email=%s, address=%s, emergency_contact=%s,
              preferred_language=%s, interpreter_required=%s, accessibility_needs=%s,
              insurance_plan_id=%s, insurance_id=%s,
              eligibility_status=CASE WHEN %s THEN 'pending' ELSE eligibility_status END,
              eligibility_checked_on=CASE WHEN %s THEN %s ELSE eligibility_checked_on END
            WHERE id=%s
        """, (after.phone,after.email,after.address,Jsonb(after.emergency_contact.model_dump()),
              after.preferred_language,after.interpreter_required,after.accessibility_needs,
              after.insurance_plan_id,after.insurance_id,new_plan,new_plan,clinic.now.date(),pid))
    clinic.refresh_phone(after.phone)
