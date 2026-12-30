"""Run with python3 src/main.py or python3 -m src.main."""
from datetime import date
import re

import psycopg
from pydantic import ValidationError

if not __package__:
    # A direct script starts in src. Add the project folder for package imports.
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import database as db
from src.clinic import Clinic
from src import registration as reg
from src.rule_engine import GUARDIAN_REPLY


def yes(question):
    # A typo should never be treated as a negative answer.
    while True:
        answer = input(question + " (yes/no): ").strip().lower()
        if answer in ("yes", "no"):
            return answer == "yes"
        print("Please enter yes or no.")


def ask_identity(label):
    # The caller supplies all three details before seeing anything on file.
    print(label)
    return reg.Identity(
        first_name=input("First name: "),
        last_name=input("Last name: "),
        date_of_birth=input("Birth date (YYYY-MM-DD): "),
        phone=input("Phone (202-555-01xx): "),
    )


def ask_list(label):
    answer = input(label + " (comma-separated, Enter for none): ")
    return [item.strip() for item in answer.split(",") if item.strip()]


def ask_contact():
    return reg.Contact(name=input("Emergency contact name: "),
                       relationship=input("Relationship: "),
                       phone=input("Contact phone (202-555-01xx): "))


def ask_insurance():
    return dict(insurance_plan_id=input("Plan ID (ins_a to ins_f): "),
                insurance_id=input("Member ID (e.g. FAKE-A-12345678): "))


def ask_address():
    return input("Fictional street address: ").strip() + ", Larkhaven, ZZ 00000"


def ask_intake(person, guardian):
    # Both the menu and LangChain chat collect this form locally.
    profile = reg.Profile(
        phone=person.phone, email=input("Email (@example.com): "),
        address=ask_address(), emergency_contact=ask_contact(),
        preferred_language=input("Preferred language: "),
        interpreter_required=yes("Interpreter needed?"),
        accessibility_needs=ask_list("Accessibility needs"),
        **ask_insurance(),
    )
    return reg.Intake(
        identity=person, guardian=guardian, profile=profile,
        primary_body_part=input("Body part: ").strip().lower(),
        allergies=ask_list("Allergies"), medicines=ask_list("Medicines"),
        medical_history=ask_list("Medical history"),
    )


def lookup_or_register(clinic):
    person = ask_identity("Patient")
    policy = reg.age_policy(clinic, person)
    if policy.get("booking_allowed") is False:
        print("Please contact the nearest children's hospital.")
        return False

    guardian = None
    if policy["guardian_required"]:
        # If an existing chart lacks a link, only staff can verify the guardian.
        reg.search_patient(clinic.cursor, person, require_guardian_link=True)
        if not yes("Is a parent or guardian participating?"):
            print("Please call back with a parent or guardian.")
            return False
        guardian = ask_identity("Adult guardian")
        reg.guardian_details(clinic, person, guardian)

    # Stop here when we find the original chart, even after many years.
    if reg.identify_by_name(clinic, person, guardian):
        return True
    if yes("Have you visited this clinic before?"):
        print("We couldn't locate your old chart. Please check the details before registering again.")
    if not yes("Start a new fictional registration with these details?"):
        return False

    form = ask_intake(person, guardian)
    print(form.model_dump_json(indent=2))
    if not yes("Save this new patient?"):
        print("Nothing saved.")
        return False
    reg.register(clinic, form, confirmed=True)
    print("Registration saved. Insurance eligibility is pending staff review.")
    return True


def show_history(clinic):
    # Only use completed visits. Do not guess why someone had an appointment.
    visit = reg.visit_summary(clinic)
    print("Your reusable clinic ID:", visit["clinic_id"])
    if visit["last_visit"]:
        print("Last visit:", visit["last_visit"])
        if visit["body_part"]:
            kind = visit["visit_type"].replace("_", " ")
            print(f"Previous visit for {visit['body_part']} with {visit['provider']} ({kind} visit).")
        if visit["classification"] == "new":
            print("Welcome back! We have your chart. After three years we schedule a new-patient visit.")
        else:
            print("Welcome back! You qualify for established-patient scheduling.")
    else:
        print("No completed visit on file.")


def edit_profile(clinic):
    before = reg.read_profile(clinic)
    print(before.model_dump_json(indent=2))
    # Only offer fields the caller can edit.
    prompts = {
        "email": lambda: input("Email (@example.com): "),
        "phone": lambda: input("Phone (202-555-01xx): "),
        "address": ask_address,
        "emergency_contact": ask_contact,
        "preferred_language": lambda: input("Preferred language: "),
        "interpreter_required": lambda: yes("Interpreter needed?"),
        "accessibility_needs": lambda: ask_list("Accessibility needs"),
    }
    print("Editable fields:", *prompts, "insurance")
    field = input("Field to change or Enter to go back: ").strip()
    if field == "insurance":
        changes = ask_insurance()
    elif field in prompts:
        changes = {field: prompts[field]()}
    else:
        return
    after = reg.Profile.model_validate({**before.model_dump(), **changes})
    print("Proposed changes:", changes)
    if yes("Save these changes?"):
        reg.update_profile(clinic, before, after, confirmed=True)
        print("Profile saved.")
        if field == "insurance" and before != after:
            print("Insurance eligibility is pending staff review.")


def guardian_delegate(clinic):
    # Do not ask for the accompanying adult's details or display any visit data.
    clinic.discard_offer()
    if not yes("Are you the child's linked guardian sending another adult in your place?"):
        print(GUARDIAN_REPLY)
        return
    try:
        if not clinic.patient_id:
            child = ask_identity("Child")
            caller = ask_identity("Your details as the guardian")
            if not reg.identify_by_name(clinic, child, caller):
                print(GUARDIAN_REPLY)
                return
        plan = clinic.preview("guardian_delegate")
        if plan["decision"] == "refer_children_hospital":
            print("Please contact the nearest children's hospital.")
            return
        if plan["decision"] != "case":
            clinic.discard_offer()
            print(GUARDIAN_REPLY)
            return
        # Do not trim, lowercase, or retry a changed answer.
        reply = input("I can send this request to the front desk for review. Type yes to send it: ")
        if reply != "yes":
            clinic.discard_offer()
            print("No request sent.")
            return
        clinic.confirm(reply=reply)
        print("Request sent to the front desk for review.")
    except (PermissionError, ValueError):
        clinic.discard_offer()
        print(GUARDIAN_REPLY)


def identify(clinic):
    # Do not display patient names until the supplied details match.
    patient_id = input("Clinic or patient ID, guardian_delegate, or Enter for name lookup: ").strip()
    if patient_id == "guardian_delegate":
        # Finish this request without entering the history or appointment menu.
        guardian_delegate(clinic)
        return False
    if not patient_id:
        return lookup_or_register(clinic)
    phone = input("Phone (202-555-01xx): ").strip()
    if db.count_phone_matches(clinic.cursor, phone) > 1:
        print("Shared phone. The patient ID and birth date identify the patient.")
    dob = date.fromisoformat(input("Patient birth date (YYYY-MM-DD): ").strip())
    guardian_id = guardian_dob = None
    if yes("Is a guardian participating?"):
        guardian_id = input("Guardian patient ID: ").strip()
        guardian_dob = date.fromisoformat(input("Guardian birth date (YYYY-MM-DD): ").strip())
    clinic.verify(patient_id, dob, phone, guardian_id, guardian_dob)
    return True


def show_visits(clinic):
    visits = clinic.appointments()
    for visit in visits:
        print(visit["id"], visit["body_part"], visit["provider_id"], visit["starts_at"])
    if not visits:
        print("No upcoming visits.")
    return visits


def run_action(clinic, action):
    # A new request replaces any previous offer, even if it only reads data.
    clinic.discard_offer()
    if action == "guardian_delegate":
        return guardian_delegate(clinic)
    # Collect only the details needed for this particular request.
    if action == "profile":
        return edit_profile(clinic)
    if action == "history":
        return show_history(clinic)
    answers = {}
    if action == "insurance":
        print(db.get_insurance(clinic.cursor, clinic.patient_id))
        return
    if action == "list":
        show_visits(clinic)
        return
    if action in ("cancel", "reschedule"):
        if not show_visits(clinic):
            return
        answers["appointment_id"] = input("Appointment ID: ").strip()
    elif action in ("book", "follow_up"):
        # Keep the body part for chart lookup even when the visit is more specific.
        part = input("Body part (e.g. knee, wrist fracture, knee replacement): ").strip().lower()
        for suffix, problem in ((" fracture", "fracture"), (" replacement", "joint_replacement")):
            if part.endswith(suffix):
                part = part[:-len(suffix)].strip()
                if part.startswith(("possible ", "suspected ", "likely ")):
                    part = part.split(" ", 1)[1]
                    answers["suspected_problem"] = problem
                else:
                    answers["problem"] = problem
                break
        answers["body_part"] = part
        injury = input("Is this a new injury? (yes/no/unsure): ").strip().lower()
        # This was the one injury question. Preserve uncertainty and continue.
        if injury not in ("yes", "no", "unsure"):
            print("Please enter yes, no or unsure. Nothing was saved.")
            return
        answers["new_injury"] = {"yes": True, "no": False, "unsure": "still_unsure"}[injury]
        suspected_fracture = answers.get("suspected_problem") == "fracture"
        if answers["new_injury"] is True:
            source = input("Source (work/personal_injury/car_accident/other): ").strip()
            answers["injury_source"] = source
            if source == "other" and not suspected_fracture:
                answers["injury_days_ago"] = int(input("How many days ago? "))
                answers["functional_problem"] = yes("Is function affected?")
                if answers["functional_problem"] and answers["injury_days_ago"] <= clinic.engine.rules["acute"]["injury_within_days"]:
                    answers["pain_days"] = int(input("How many days of pain? Enter 0 for none: "))
        if answers["new_injury"] is not True or (suspected_fracture and answers.get("injury_source") == "other"):
            answers["has_symptoms"] = yes("Are you reporting symptoms?")
            if answers["has_symptoms"] or suspected_fracture:
                answers["recent_surgery"] = yes("Any surgery in the last 90 days, including elsewhere?")
                if answers["has_symptoms"] and not answers["recent_surgery"]:
                    answers["worsening_or_cannot_wait"] = yes("Getting worse or unable to wait?")
    elif action == "refill":
        answers["medicine"] = input("Medicine name: ").strip()
        answers["days_left"] = int(input("Days left: "))
    elif action in ("records", "referral", "forms"):
        answers["is_legal_request"] = yes("Legal request?")
        answers["deadline_stated"] = yes("Did the caller state a deadline?")
    elif action == "imaging_result":
        answers["body_part"] = input("Body part: ").strip().lower()

    plan = clinic.preview(action, **answers)
    decision = plan["decision"]
    print("Decision:", decision)
    slot_id = None
    if decision == "search_slots":
        if not plan["slots"]:
            clinic.discard_offer()
            print("No eligible openings in the demo calendar.")
            return
        # Show the time in the clinic's time zone before asking for confirmation.
        for slot in plan["slots"]:
            print(slot["id"], slot["provider_id"], slot["location_id"], slot["starts_at"],
                  "Arrive", slot["arrival_minutes"], "minutes early")
        slot_id = input("Choose a listed slot ID or press Enter to go back: ").strip()
        if not slot_id:
            clinic.discard_offer()
            return
        if not any(s["id"] == slot_id for s in plan["slots"]):
            clinic.discard_offer()
            print("That slot was not offered. Nothing was saved.")
            return
    elif decision in ("case", "flag_unknown"):
        print("Staff queue:", plan["queue_id"], "Priority:", plan["urgency"])
        print("Reason:", plan["rules_triggered"])
        if plan.get("requires_exact_yes"):
            reply = input("Type yes to send this request to the front desk for review: ")
            if reply == "yes":
                print("Saved ID:", clinic.confirm(reply=reply))
            else:
                clinic.discard_offer()
                print("No request sent.")
            return
    elif decision != "cancel":
        print(plan)
        return
    # Nothing is written until the user types yes.
    if yes("Save this change to the demo database?"):
        print("Saved ID:", clinic.confirm(confirmed=True, slot_id=slot_id))
    else:
        clinic.discard_offer()


def handle_urgent_start():
    # This step works even if PostgreSQL is unavailable.
    flags = input("Emergency codes or post_op_concern (comma-separated, Enter for none): ")
    # Keep the comma in "hot, swollen calf" from splitting one symptom in two.
    flags = re.sub(r"hot,\s*swollen calf", "hot swollen calf", flags, flags=re.I)
    codes = [s.strip().lower() for s in flags.split(",") if s.strip()]
    if not codes:
        return False
    clinic = Clinic(None)
    symptoms = [code for code in codes if code != "post_op_concern"]
    intent = "post_op_concern" if "post_op_concern" in codes else "book"
    try:
        plan = clinic.triage_unverified(intent, symptoms=symptoms)
    except PermissionError:
        print("For a routine request, restart and press Enter to sign in.")
        return True
    if plan.get("missing_field") == "recent_surgery":
        recent = yes(plan["question"])
        plan = clinic.triage_unverified(intent, symptoms=symptoms, recent_surgery=recent)
    if plan["decision"] == "ask":
        print(plan["question"])
        return True
    if plan["decision"] == "emergency":
        # Give the message immediately, before asking about additional routing.
        print("Please contact emergency services now.")
        if not yes("Was there surgery within the last 90 days?"):
            return True
        plan = clinic.triage_unverified(intent, symptoms=symptoms, recent_surgery=True)
    if plan.get("queue_id") == "nurse_triage":
        print("Demo routing: nurse triage. No live transfer was made.")
    return True


def main():
    if handle_urgent_start():
        return
    # One run opens one PostgreSQL connection and ONE cursor.
    # Every function uses this same cursor until you quit the menu.
    with db.connect_database() as connection:
        with connection.cursor() as cursor:
            clinic = Clinic(cursor)
            print("Fictional clinic demo |", clinic.now)
            try:
                if not identify(clinic):
                    return
                show_history(clinic)
            except ValidationError as error:
                field = error.errors()[0]["loc"]
                print("Please check the fictional details for", *field)
                return
            except (PermissionError, ValueError) as error:
                print(error)
                return
            actions = "history profile list insurance book follow_up reschedule cancel refill records billing_amount surgery_time imaging_result referral guardian_delegate"
            while True:
                print("Options:", actions, "quit")
                action = input("Action: ").strip()
                if action == "quit":
                    break
                if action in actions.split():
                    try:
                        run_action(clinic, action)
                    except ValidationError as error:
                        print("Please check the fictional details for", *error.errors()[0]["loc"])
                    except (ValueError, PermissionError) as error:
                        print("Change not saved.", error)
                    except psycopg.Error as error:
                        print("Change not saved.", type(error).__name__, "Please review your input.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, PermissionError, psycopg.Error) as error:
        print("Could not start session. Check database and demo details.", type(error).__name__)
