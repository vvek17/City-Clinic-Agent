"""PostgreSQL queries for the fictional clinic. The caller owns the cursor."""
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect_database():
    # Use the original demo on this Mac unless a different database is configured.
    # Autocommit keeps a transaction from sitting open while you type an answer.
    # The scheduling code starts a short transaction when a change is confirmed.
    return psycopg.connect(
        host=os.getenv("PGHOST", "/tmp/ccdb.ozZjHEZO"),
        dbname=os.getenv("PGDATABASE", "final_check"),
        row_factory=dict_row,
        autocommit=True,
    )


def count_phone_matches(cursor, phone):
    # Family members share numbers. A count tells us whether to ask who is calling
    # without showing any names to an unverified caller.
    cursor.execute("SELECT count(*) AS matches FROM patients WHERE phone = %s", (phone,))
    return cursor.fetchone()["matches"]


def verify_patient(cursor, patient_id, dob, phone, guardian_id=None, guardian_dob=None, *, as_of):
    # Use birthdays on the chart and the clinic's date, not the computer's date.
    cursor.execute("""
        SELECT p.id, p.guardian_patient_id,
               extract(year from age(%s::date, p.date_of_birth)) < 18 AS is_minor,
               extract(year from age(%s::date, g.date_of_birth)) >= 18 AS adult_guardian,
               (g.id = %s AND g.date_of_birth = %s) AS guardian_matches
        FROM patients p
        LEFT JOIN patients g ON g.id = p.guardian_patient_id
        WHERE p.id = %s AND p.date_of_birth = %s AND p.phone = %s
    """, (as_of, as_of, guardian_id, guardian_dob, patient_id, dob, phone))
    patient = cursor.fetchone()
    if not patient:
        return None
    if patient["is_minor"] and not patient["adult_guardian"]:
        raise PermissionError("Please contact front desk staff for guardian verification.")
    # Keep the existing check for any chart with a guardian link.
    if patient["guardian_patient_id"] is not None and not patient["guardian_matches"]:
        return None
    return patient


# The following queries are internal. The session checks identity before using them.
def get_patient_details(cursor, patient_id):
    cursor.execute("""
        SELECT id, first_name, last_name, date_of_birth, guardian_name,
               insurance_plan_id, last_visit_date, last_provider_id, last_location_id
        FROM patients WHERE id = %s
    """, (patient_id,))
    return cursor.fetchone()


def find_patient(cursor, patient_id):
    cursor.execute("SELECT first_name, last_name FROM patients WHERE id = %s", (patient_id,))
    return cursor.fetchone()


def get_patient_history(cursor, patient_id):
    # Keep clinical fields out of the ordinary appointment screen.
    cursor.execute("""
        SELECT medical_history, allergies, medicines FROM patients WHERE id = %s
    """, (patient_id,))
    return cursor.fetchone()


def get_insurance(cursor, patient_id):
    # JOIN connects a patient's individual coverage to the plan's network status.
    cursor.execute("""
        SELECT p.insurance_plan_id, i.name AS insurance_name, i.in_network,
               i.plan_type, p.eligibility_status
        FROM patients p JOIN insurance_plans i ON p.insurance_plan_id = i.id
        WHERE p.id = %s
    """, (patient_id,))
    return cursor.fetchone()


def get_surgeries(cursor, patient_id):
    # A patient may have multiple operations, so use fetchall instead of fetchone.
    cursor.execute("""
        SELECT surgery_date, body_part, provider_id FROM surgeries
        WHERE patient_id = %s ORDER BY surgery_date DESC
    """, (patient_id,))
    return cursor.fetchall()


def get_imaging(cursor, patient_id, body_part):
    # Look up dates and body parts only. The receptionist cannot give results.
    cursor.execute("""
        SELECT imaging_date, body_part, modality FROM imaging_records
        WHERE patient_id = %s AND body_part = %s ORDER BY imaging_date DESC
    """, (patient_id, body_part))
    return cursor.fetchall()


def get_care_team(cursor, patient_id, part):
    # A doctor who treated a knee is not necessarily the patient's shoulder doctor.
    cursor.execute("""
        SELECT treating_surgeon_id, last_app_id FROM care_problems
        WHERE patient_id = %s AND COALESCE(body_region, injury_type) = %s
    """, (patient_id, part))
    return cursor.fetchone()


def get_prescription(cursor, patient_id, medicine):
    cursor.execute("""
        SELECT medicine_name, prescriber_id FROM prescriptions
        WHERE patient_id = %s AND lower(medicine_name) = lower(%s)
    """, (patient_id, medicine))
    return cursor.fetchone()


def get_appointments(cursor, patient_id, now):
    # The slot holds the time. The appointment tells us who owns it.
    cursor.execute("""
        SELECT a.id, a.slot_id, a.body_part, a.provider_id, a.visit_type,
               a.location_id, a.arrival_minutes, s.starts_at, s.slot_type
        FROM appointments a JOIN slots s ON s.id = a.slot_id
        WHERE a.patient_id = %s AND a.status = 'booked' AND s.starts_at > %s
        ORDER BY s.starts_at
    """, (patient_id, now))
    return cursor.fetchall()


def search_slots(cursor, patient_id, plan, now):
    # Only return open slots long enough for this visit. Exclude times that
    # overlap a different appointment belonging to this patient.
    cursor.execute("""
        SELECT s.id, s.provider_id, s.location_id, s.starts_at, s.ends_at
        FROM slots s JOIN provider_locations l USING (provider_id, location_id)
        WHERE s.status = 'open' AND s.starts_at > %s AND s.slot_type = %s
          AND s.provider_id = ANY(%s) AND s.location_id = ANY(%s)
          AND s.ends_at - s.starts_at >= make_interval(mins => %s)
          AND NOT EXISTS (
            SELECT 1 FROM appointments a JOIN slots old ON a.slot_id = old.id
            WHERE a.patient_id = %s AND a.status = 'booked'
              AND a.id IS DISTINCT FROM %s
              AND old.starts_at < s.ends_at AND old.ends_at > s.starts_at
          )
        ORDER BY s.starts_at, s.id
    """, (now, plan["slot_type"], plan["eligible_provider_ids"], plan["eligible_location_ids"],
          plan["visit_minutes"], patient_id, plan.get("appointment_id")))
    return cursor.fetchall()


def lock_patient(cursor, patient_id):
    # Two sessions changing the same patient's schedule must take turns.
    cursor.execute("SELECT id FROM patients WHERE id = %s FOR UPDATE", (patient_id,))
    if cursor.fetchone() is None:
        raise PermissionError("Patient unavailable")


def reserve_slot(cursor, slot):
    # Only one caller can change this open slot to booked. Check the details
    # again in case the calendar changed since the caller saw the offer.
    cursor.execute("""
        UPDATE slots SET status = 'booked'
        WHERE id = %s AND status = 'open' AND provider_id = %s AND location_id = %s
          AND starts_at = %s AND ends_at = %s AND slot_type = %s
    """, (slot["id"], slot["provider_id"], slot["location_id"], slot["starts_at"],
          slot["ends_at"], slot["slot_type"]))
    if cursor.rowcount != 1:
        raise ValueError("Slot unavailable. Search again.")


def book_appointment(cursor, patient_id, part, slot, now):
    # Slot reservation and appointment creation share one transaction.
    reserve_slot(cursor, slot)
    appointment_id = "appt_" + uuid4().hex
    cursor.execute("""
        INSERT INTO appointments
          (id, patient_id, slot_id, provider_id, location_id, body_part,
           visit_type, arrival_minutes, status, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'booked',%s)
    """, (appointment_id, patient_id, slot["id"], slot["provider_id"], slot["location_id"],
          part, slot["visit_type"], slot["arrival_minutes"], now))
    return appointment_id


def release_slot(cursor, slot_id):
    cursor.execute("UPDATE slots SET status = 'open' WHERE id = %s AND status = 'booked'", (slot_id,))
    if cursor.rowcount != 1:
        raise ValueError("The old slot has changed.")


def reschedule_appointment(cursor, patient_id, old, slot):
    # Keep the appointment ID and doctor. Release the old time only after
    # we have successfully secured the new time.
    reserve_slot(cursor, slot)
    cursor.execute("""
        UPDATE appointments SET slot_id = %s, location_id = %s, arrival_minutes = %s
        WHERE id = %s AND patient_id = %s AND slot_id = %s
          AND provider_id = %s AND status = 'booked'
    """, (slot["id"], slot["location_id"], slot["arrival_minutes"], old["id"],
          patient_id, old["slot_id"], slot["provider_id"]))
    if cursor.rowcount != 1:
        raise ValueError("Appointment changed. Search again.")
    release_slot(cursor, old["slot_id"])
    return old["id"]


def cancel_appointment(cursor, patient_id, old):
    # Keep a cancelled row for history. The slot becomes available again.
    cursor.execute("""
        UPDATE appointments SET status = 'cancelled'
        WHERE id = %s AND patient_id = %s AND slot_id = %s AND status = 'booked'
    """, (old["id"], patient_id, old["slot_id"]))
    if cursor.rowcount != 1:
        raise ValueError("Appointment unavailable.")
    release_slot(cursor, old["slot_id"])
    return old["id"]


def create_case(cursor, patient_id, category, decision, now, medicine=None, days=None):
    # The rule engine picks the queue and urgency. Store only a short summary.
    case_id = "case_" + uuid4().hex
    summary = category.replace("_", " ")
    if category == "guardian_delegate":
        summary = "Guardian cannot attend. Please review another adult bringing the child."
    history = [{"action": "opened", "at": now.isoformat()},
               {"action": "assigned", "at": now.isoformat(), "queue_id": decision["queue_id"]}]
    cursor.execute("""
        INSERT INTO cases (id, patient_id, queue_id, case_type, urgency, history,
          summary, created_at, medicine_name, days_left, provider_id, due_date, is_legal_request)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (case_id, patient_id, decision["queue_id"], category, decision["urgency"],
          Jsonb(history), summary, now, medicine, days,
          decision.get("provider_id"), decision.get("due_date"), decision.get("is_legal_request", False)))
    return case_id
