"""In-memory stand-in for PostgreSQL, loaded from data/seed.json.

Only the database reads and writes are replaced. Each function below mirrors the query of
the same name in src/database.py (and search_patient and register in src/registration.py). The real
Clinic, Conversation and RuleEngine run unchanged on top of it.

The replacement is only used when the cursor is a DemoCursor, so the PostgreSQL code path
and its tests are not affected. Bookings last until the server restarts.
"""
import json
import threading
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from secrets import randbelow
from uuid import uuid4
from zoneinfo import ZoneInfo

from src import clinic as clinic_module
from src import database as real_db
from src import registration as reg

ROOT = Path(__file__).resolve().parents[1] / "database"
ZONE = ZoneInfo(json.loads((ROOT / "clinic_rules.json").read_text())["timezone"])


def _date(value):
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _moment(value):
    # Seed timestamps are clinic local time, as load_seed.py sets the session time zone.
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


def _years(born, on):
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


class Store:
    """All tables in memory. One lock: one change at a time, like the patient row lock."""

    def __init__(self, seed_path=ROOT / "data/seed.json"):
        self.seed_path = Path(seed_path)
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        """Reload the seed data. Every booking, cancellation and request is forgotten."""
        with self.lock:
            self._load(json.loads(self.seed_path.read_text()))

    def _load(self, data):
        self.patients = {}
        for row in data["patients"]:
            row = dict(row)
            row.pop("age_years", None)
            for key in ("date_of_birth", "last_visit_date", "eligibility_checked_on"):
                row[key] = _date(row.get(key))
            self.patients[row["id"]] = row
        self.plans = {row["id"]: dict(row) for row in data["insurance_plans"]}
        self.providers = {row["id"]: dict(row) for row in data["providers"]}
        self.locations = {row["id"]: dict(row) for row in data["locations"]}
        self.slots = {}
        for row in data["slots"]:
            self.slots[row["id"]] = dict(row, starts_at=_moment(row["starts_at"]), ends_at=_moment(row["ends_at"]))
        self.appointments = [dict(row, created_at=_moment(row["created_at"])) for row in data["appointments"]]
        self.surgeries = [dict(row, surgery_date=_date(row["surgery_date"])) for row in data["surgeries"]]
        self.imaging = [dict(row, imaging_date=_date(row["imaging_date"])) for row in data["imaging_records"]]
        self.care_problems = [dict(row) for row in data["care_problems"]]
        self.prescriptions = [dict(row) for row in data["prescriptions"]]
        self.provider_locations = {(r["provider_id"], r["location_id"]) for r in data["provider_locations"]}
        self.cases = [dict(row) for row in data["cases"]]

    def cursor(self):
        return DemoCursor(self)


class _Connection:
    def __init__(self, store):
        self.store = store

    @contextmanager
    def transaction(self):
        # All or nothing, like a PostgreSQL transaction: undo every change on an error.
        store = self.store
        with store.lock:
            saved = deepcopy((store.patients, store.slots, store.appointments, store.cases))
            try:
                yield
            except BaseException:
                store.patients, store.slots, store.appointments, store.cases = saved
                raise


class DemoCursor:
    """Passed to Clinic in place of a psycopg cursor. Raw SQL is not supported."""

    def __init__(self, store):
        self.store = store
        self.connection = _Connection(store)

    def execute(self, *args, **kwargs):
        raise NotImplementedError("The demo store has no SQL. Add an in-memory function instead.")


# ----- mirrors of src/database.py ------------------------------------------------
def count_phone_matches(cursor, phone):
    return sum(p["phone"] == phone for p in cursor.store.patients.values())


def verify_patient(cursor, patient_id, dob, phone, guardian_id=None, guardian_dob=None, *, as_of):
    s = cursor.store
    p = s.patients.get(patient_id)
    if not p or p["date_of_birth"] != _date(dob) or p["phone"] != phone:
        return None
    g = s.patients.get(p["guardian_patient_id"]) if p["guardian_patient_id"] else None
    patient = {
        "id": p["id"], "guardian_patient_id": p["guardian_patient_id"],
        "is_minor": _years(p["date_of_birth"], as_of) < 18,
        "adult_guardian": (_years(g["date_of_birth"], as_of) >= 18) if g else None,
        "guardian_matches": bool(g and g["id"] == guardian_id and g["date_of_birth"] == _date(guardian_dob)),
    }
    if patient["is_minor"] and not patient["adult_guardian"]:
        raise PermissionError("Please contact front desk staff for guardian verification.")
    if patient["guardian_patient_id"] is not None and not patient["guardian_matches"]:
        return None
    return patient


def get_patient_details(cursor, patient_id):
    p = cursor.store.patients.get(patient_id)
    if not p:
        return None
    keys = ("id", "first_name", "last_name", "date_of_birth", "guardian_name", "insurance_plan_id",
            "last_visit_date", "last_provider_id", "last_location_id")
    return {k: p.get(k) for k in keys}


def find_patient(cursor, patient_id):
    p = cursor.store.patients.get(patient_id)
    return {"first_name": p["first_name"], "last_name": p["last_name"]} if p else None


def get_patient_history(cursor, patient_id):
    p = cursor.store.patients.get(patient_id)
    return {k: deepcopy(p[k]) for k in ("medical_history", "allergies", "medicines")} if p else None


def get_insurance(cursor, patient_id):
    s = cursor.store
    p = s.patients.get(patient_id)
    plan = s.plans.get(p["insurance_plan_id"]) if p else None
    if not plan:
        return None
    return {"insurance_plan_id": plan["id"], "insurance_name": plan["name"], "in_network": plan["in_network"],
            "plan_type": plan["plan_type"], "eligibility_status": p["eligibility_status"]}


def get_surgeries(cursor, patient_id):
    rows = [r for r in cursor.store.surgeries if r["patient_id"] == patient_id]
    rows.sort(key=lambda r: r["surgery_date"], reverse=True)
    return [{"surgery_date": r["surgery_date"], "body_part": r["body_part"], "provider_id": r["provider_id"]}
            for r in rows]


def get_imaging(cursor, patient_id, body_part):
    rows = [r for r in cursor.store.imaging if r["patient_id"] == patient_id and r["body_part"] == body_part]
    rows.sort(key=lambda r: r["imaging_date"], reverse=True)
    return [{"imaging_date": r["imaging_date"], "body_part": r["body_part"], "modality": r["modality"]}
            for r in rows]


def get_care_team(cursor, patient_id, part):
    for r in cursor.store.care_problems:
        region = r["body_region"] if r["body_region"] is not None else r["injury_type"]
        if r["patient_id"] == patient_id and region == part:
            return {"treating_surgeon_id": r["treating_surgeon_id"], "last_app_id": r["last_app_id"]}
    return None


def get_prescription(cursor, patient_id, medicine):
    for r in cursor.store.prescriptions:
        if r["patient_id"] == patient_id and r["medicine_name"].lower() == str(medicine).lower():
            return {"medicine_name": r["medicine_name"], "prescriber_id": r["prescriber_id"]}
    return None


def get_appointments(cursor, patient_id, now):
    s = cursor.store
    rows = []
    for a in s.appointments:
        slot = s.slots[a["slot_id"]]
        if a["patient_id"] == patient_id and a["status"] == "booked" and slot["starts_at"] > now:
            rows.append({"id": a["id"], "slot_id": a["slot_id"], "body_part": a["body_part"],
                         "provider_id": a["provider_id"], "visit_type": a["visit_type"],
                         "location_id": a["location_id"], "arrival_minutes": a["arrival_minutes"],
                         "starts_at": slot["starts_at"], "slot_type": slot["slot_type"]})
    rows.sort(key=lambda r: r["starts_at"])
    return rows


def search_slots(cursor, patient_id, plan, now):
    s = cursor.store
    minutes = timedelta(minutes=plan["visit_minutes"])
    mine = [s.slots[a["slot_id"]] for a in s.appointments
            if a["patient_id"] == patient_id and a["status"] == "booked" and a["id"] != plan.get("appointment_id")]
    rows = []
    for slot in s.slots.values():
        if (slot["status"] != "open" or slot["starts_at"] <= now or slot["slot_type"] != plan["slot_type"]
                or slot["provider_id"] not in plan["eligible_provider_ids"]
                or slot["location_id"] not in plan["eligible_location_ids"]
                or (slot["provider_id"], slot["location_id"]) not in s.provider_locations
                or slot["ends_at"] - slot["starts_at"] < minutes):
            continue
        if any(old["starts_at"] < slot["ends_at"] and old["ends_at"] > slot["starts_at"] for old in mine):
            continue
        rows.append(slot)
    rows.sort(key=lambda r: (r["starts_at"], r["id"]))
    return [{k: r[k] for k in ("id", "provider_id", "location_id", "starts_at", "ends_at")} for r in rows]


def lock_patient(cursor, patient_id):
    if patient_id not in cursor.store.patients:
        raise PermissionError("Patient unavailable")


def reserve_slot(cursor, slot):
    row = cursor.store.slots.get(slot["id"])
    if not row or row["status"] != "open" or any(
            row[k] != slot[k] for k in ("provider_id", "location_id", "starts_at", "ends_at", "slot_type")):
        raise ValueError("Slot unavailable. Search again.")
    row["status"] = "booked"


def book_appointment(cursor, patient_id, part, slot, now):
    reserve_slot(cursor, slot)
    appointment_id = "appt_" + uuid4().hex
    cursor.store.appointments.append({
        "id": appointment_id, "patient_id": patient_id, "slot_id": slot["id"],
        "provider_id": slot["provider_id"], "location_id": slot["location_id"], "body_part": part,
        "visit_type": slot["visit_type"], "status": "booked", "created_at": now,
        "arrival_minutes": slot["arrival_minutes"], "visit_mode": "in_person"})
    return appointment_id


def release_slot(cursor, slot_id):
    row = cursor.store.slots.get(slot_id)
    if not row or row["status"] != "booked":
        raise ValueError("The old slot has changed.")
    row["status"] = "open"


def _own_booked(cursor, patient_id, old, **extra):
    for a in cursor.store.appointments:
        if (a["id"] == old["id"] and a["patient_id"] == patient_id and a["slot_id"] == old["slot_id"]
                and a["status"] == "booked" and all(a[k] == v for k, v in extra.items())):
            return a
    return None


def reschedule_appointment(cursor, patient_id, old, slot):
    reserve_slot(cursor, slot)
    row = _own_booked(cursor, patient_id, old, provider_id=slot["provider_id"])
    if not row:
        raise ValueError("Appointment changed. Search again.")
    row.update(slot_id=slot["id"], location_id=slot["location_id"], arrival_minutes=slot["arrival_minutes"])
    release_slot(cursor, old["slot_id"])
    return old["id"]


def cancel_appointment(cursor, patient_id, old):
    row = _own_booked(cursor, patient_id, old)
    if not row:
        raise ValueError("Appointment unavailable.")
    row["status"] = "cancelled"
    release_slot(cursor, old["slot_id"])
    return old["id"]


def create_case(cursor, patient_id, category, decision, now, medicine=None, days=None):
    case_id = "case_" + uuid4().hex
    summary = category.replace("_", " ")
    if category == "guardian_delegate":
        summary = "Guardian cannot attend. Please review another adult bringing the child."
    history = [{"action": "opened", "at": now.isoformat()},
               {"action": "assigned", "at": now.isoformat(), "queue_id": decision["queue_id"]}]
    cursor.store.cases.append({
        "id": case_id, "patient_id": patient_id, "queue_id": decision["queue_id"], "case_type": category,
        "urgency": decision["urgency"], "status": "open", "summary": summary, "created_at": now,
        "history": history, "medicine_name": medicine, "provider_id": decision.get("provider_id"),
        "location_id": None, "is_legal_request": decision.get("is_legal_request", False),
        "due_date": decision.get("due_date"), "days_left": days})
    return case_id


# ----- mirror of src/registration.search_patient -----------------------------------
def search_patient(cursor, person, *, require_guardian_link=False):
    first, last = person.first_name.lower(), person.last_name.lower()
    rows = []
    for p in cursor.store.patients.values():
        same_name = p["first_name"].lower() == first and p["last_name"].lower() == last
        if same_name or (p["date_of_birth"] == person.date_of_birth and p["phone"] == person.phone):
            rows.append(dict(p, same_name=same_name))
    if not rows:
        return None
    if (len(rows) != 1 or not rows[0]["same_name"] or rows[0]["phone"] != person.phone
            or rows[0]["date_of_birth"] != person.date_of_birth):
        raise PermissionError("Possible existing record. Ask the front desk to verify before registering.")
    if require_guardian_link and rows[0]["guardian_patient_id"] is None:
        raise PermissionError("Please contact front desk staff for guardian verification.")
    return rows[0]["id"]


# ----- mirror of src/registration.register ------------------------------------------
def _check_plan(store, profile):
    # Same checks as registration._check_plan.
    if profile.insurance_plan_id not in store.plans or profile.insurance_plan_id != "ins_" + profile.insurance_id[5].lower():
        raise ValueError("Check the plan and fictional member number.")
    if any(p["insurance_id"] == profile.insurance_id for p in store.patients.values()):
        raise ValueError("Possible duplicate member. Ask the front desk to verify.")


def _new_id(store):
    while True:
        pid = "pat_" + str(100000 + randbelow(900000))
        if pid not in store.patients:
            return pid


def register(clinic, intake, *, confirmed=False):
    """Same checks, in the same order, as registration.register. Saves to memory instead."""
    clinic.sign_out()
    person, profile = intake.identity, intake.profile
    policy = reg.age_policy(clinic, person)
    if policy.get("booking_allowed") is False:
        raise PermissionError(policy["referral_target"])
    if profile.phone != person.phone:
        raise ValueError("The phone must match the lookup.")
    if confirmed is not True:
        raise PermissionError("Registration requires confirmation.")

    cursor = clinic.cursor
    store = cursor.store
    with cursor.connection.transaction():
        if search_patient(cursor, person):
            raise ValueError("Use the existing record.")
        _check_plan(store, profile)
        gid, guardian_dob = reg.guardian_details(clinic, person, intake.guardian)
        pid = _new_id(store)
        policy_id = "FAKE-POL-" + pid[4:]
        guardian_name = None
        if gid:
            adult = store.patients[gid]
            if adult["insurance_plan_id"] != profile.insurance_plan_id or intake.guardian.phone != profile.phone:
                raise ValueError("Separate guardian plans or contacts require front desk review.")
            guardian_name = adult["first_name"] + " " + adult["last_name"]
            policy_id = adult["policy_id"]
        store.patients[pid] = {
            "id": pid, "first_name": person.first_name, "last_name": person.last_name,
            "date_of_birth": person.date_of_birth, "phone": profile.phone, "email": profile.email,
            "address": profile.address, "insurance_id": profile.insurance_id,
            "primary_body_part": intake.primary_body_part, "guardian_patient_id": gid,
            "guardian_name": guardian_name, "subscriber_patient_id": gid or pid,
            "emergency_contact": profile.emergency_contact.model_dump(),
            "preferred_language": profile.preferred_language,
            "interpreter_required": profile.interpreter_required,
            "accessibility_needs": list(profile.accessibility_needs), "policy_id": policy_id,
            "eligibility_checked_on": clinic.now.date(), "eligibility_status": "pending",
            "insurance_plan_id": profile.insurance_plan_id,
            "allergies": [{"substance": v} for v in intake.allergies],
            "medicines": [{"name": v} for v in intake.medicines],
            "medical_history": [{"condition": v, "status": "reported"} for v in intake.medical_history],
            "last_visit_date": None, "last_provider_id": None, "last_location_id": None,
            "preferred_location_id": None, "is_fictional": True,
        }
        clinic.verify(pid, person.date_of_birth, person.phone, gid, guardian_dob)
    return reg.clinic_id(pid)


# ----- routing: demo cursors use the functions above, real cursors use PostgreSQL --------
_MIRRORED = {name: obj for name, obj in dict(globals()).items()
             if callable(obj) and hasattr(real_db, name) and name != "connect_database"}


class _Router:
    def __getattr__(self, name):
        real = getattr(real_db, name)
        demo = _MIRRORED.get(name)
        if demo is None:
            return real

        def call(cursor, *args, **kwargs):
            return (demo if isinstance(cursor, DemoCursor) else real)(cursor, *args, **kwargs)
        return call


_real_search_patient = reg.search_patient


def _search_patient(cursor, person, **kwargs):
    if isinstance(cursor, DemoCursor):
        return search_patient(cursor, person, **kwargs)
    return _real_search_patient(cursor, person, **kwargs)


_real_register = reg.register


def _register(clinic, intake, **kwargs):
    if isinstance(clinic.cursor, DemoCursor):
        return register(clinic, intake, **kwargs)
    return _real_register(clinic, intake, **kwargs)


def install():
    """Route demo cursors to memory. Safe to call more than once."""
    if not isinstance(clinic_module.db, _Router):
        clinic_module.db = _Router()
    if reg.search_patient is not _search_patient:
        reg.search_patient = _search_patient
    if reg.register is not _register:
        reg.register = _register
