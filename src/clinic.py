"""One verified patient session, one shared cursor, no external services."""
from copy import deepcopy
from datetime import timedelta

from . import database as db
from .rule_engine import GUARDIAN_REPLY, SUPPORTED_INTENTS, Request, RuleEngine, ask
from .registration import database_id, identify_by_name


def coverage(plan):
    # Network membership and the patient's individual eligibility are different.
    if not plan:
        return "unlisted_plan"
    if plan["eligibility_status"] != "active":
        return "inactive_or_pending_eligibility"
    if plan["in_network"]:
        return "in_network"
    if plan["plan_type"] in ("public", "managed_public"):
        return "public_out_of_network"
    return "other_out_of_network"


class Clinic:
    def __init__(self, cursor):
        self.cursor = cursor
        self.engine = RuleEngine()
        self.now = self.engine.clock()
        self.sign_out()

    def discard_offer(self):
        # Forget the proposed change without signing the patient out.
        self._pending = None

    def sign_out(self):
        # Forget the previous patient and any unconfirmed booking.
        self._patient_id = None
        self.discard_offer()
        self._credentials = None
        self._guardian_confirmed = False

    def _check_credentials(self, credentials):
        try:
            match = db.verify_patient(self.cursor, *credentials, as_of=self.now.date())
        except PermissionError:
            self.sign_out()
            raise
        if not match:
            self.sign_out()
            raise PermissionError("Patient or guardian details did not match.")
        # Only a matching adult from the linked chart counts as a guardian.
        self._guardian_confirmed = bool(match["adult_guardian"] and match["guardian_matches"])
        return match

    def require_verified(self):
        if not self.patient_id:
            raise PermissionError("Verify patient first.")
        return self._check_credentials(self._credentials)

    def lookup_patient(self, person, guardian=None):
        return identify_by_name(self, person, guardian)

    def _require_linked_guardian(self):
        # Only the linked adult can request review on a child's chart.
        try:
            match = self.require_verified()
        except PermissionError:
            raise PermissionError(GUARDIAN_REPLY) from None
        if not match["is_minor"] or not self._guardian_confirmed:
            raise PermissionError(GUARDIAN_REPLY)

    def refresh_phone(self, phone):
        # Keep the same chart open after a confirmed phone change.
        pid, dob, _, guardian, birthday = self._credentials
        self.verify(pid, dob, phone, guardian, birthday)

    def verify(self, patient_id, dob, phone, guardian_id=None, guardian_dob=None):
        # Clear any previous session before checking new credentials.
        self.sign_out()
        patient_id = database_id(patient_id)
        if guardian_id:
            guardian_id = database_id(guardian_id)
        credentials = (patient_id, dob, phone, guardian_id, guardian_dob)
        match = self._check_credentials(credentials)
        self._credentials = credentials
        self._patient_id = match["id"]

    @property
    def patient_id(self):
        # Only verify() sets the current patient. Requests cannot supply another ID.
        return self._patient_id

    def appointments(self):
        if not self.patient_id:
            raise PermissionError("Verify patient first.")
        return db.get_appointments(self.cursor, self.patient_id, self.now)

    def _patient_details(self):
        return db.get_patient_details(self.cursor, self.patient_id)

    def _insurance(self):
        return db.get_insurance(self.cursor, self.patient_id)

    def _facts(self, intent, answers):
        # Only allow caller-supplied facts here. Age, coverage, appointment
        # ownership and providers must come from PostgreSQL.
        allowed = {"body_part", "problem", "suspected_problem", "symptoms", "has_symptoms", "worsening_or_cannot_wait",
                   "recent_surgery", "injury_source", "new_injury", "injury_days_ago",
                   "functional_problem", "pain_days", "requested_date", "location_ids",
                   "requested_provider_id", "deadline_stated", "is_legal_request",
                   "days_left", "medicine", "appointment_id"}
        if set(answers) - allowed:
            raise ValueError("Unsupported input field.")
        pid = self.patient_id
        patient = self._patient_details()
        facts = {k:v for k,v in answers.items() if k not in ("medicine","appointment_id")}
        facts.update(intent=intent, now=self.now, date_of_birth=patient["date_of_birth"],
                     guardian_confirmed=self._guardian_confirmed,
                     last_visit_date=patient["last_visit_date"])
        facts["surgery_dates"] = [op["surgery_date"] for op in db.get_surgeries(self.cursor, pid)]
        # Use the medicine's prescriber, which may differ from the last doctor.
        if intent == "refill" and answers.get("medicine") is not None:
            drug = db.get_prescription(self.cursor, pid, answers.get("medicine"))
            if not drug:
                raise ValueError("Please check the medicine name.")
            facts["prescriber_id"] = drug["prescriber_id"]

        # Look only at this patient's visits. A different patient's appointment
        # ID must never be accepted, even if the caller knows it.
        old = None
        if intent in ("book", "follow_up", "cancel", "reschedule"):
            visits = self.appointments()
            if intent in ("cancel", "reschedule") and answers.get("appointment_id") is not None:
                old = next((v for v in visits if v["id"] == answers.get("appointment_id")), None)
                if not old:
                    raise PermissionError("No matching upcoming appointment.")
                facts.update(existing_appointment_id=old["id"], existing_provider_id=old["provider_id"],
                             body_part=old["body_part"])
            elif intent in ("book", "follow_up"):
                old = next((v for v in visits if v["body_part"] == facts.get("body_part")), None)
                if old:
                    facts["existing_appointment_id"] = old["id"]
            facts["insurance"] = coverage(self._insurance())

        # Match history to the requested body part. Scans are newest first.
        part = facts.get("body_part")
        if part:
            team = db.get_care_team(self.cursor, pid, part)
            if team:
                facts.update(team)
            scans = db.get_imaging(self.cursor, pid, part)
            facts["has_imaging"] = bool(scans)
            if scans:
                facts["imaging_date"] = scans[0]["imaging_date"]
                facts["imaging_body_part"] = part
        return facts, old, patient["last_location_id"]

    def _options(self, plan, facts, old, last_site):
        # Recheck the rules on each actual appointment date. A scan valid
        # today may be too old by the time the patient arrives.
        options = []
        visit = old["visit_type"] if old else plan["visit_type"]
        minutes = self.engine.rules["patient_classification"]["visit_minutes"][visit]
        for slot in db.search_slots(self.cursor, self.patient_id, plan, self.now):
            start = slot["starts_at"].astimezone(self.engine.zone)
            day = start.date()
            provider = slot["provider_id"]
            site = slot["location_id"]
            if plan["date"] and str(day) != plan["date"]:
                continue
            if site not in plan["locations_by_provider"][provider]:
                continue
            if slot["ends_at"] - start < timedelta(minutes=minutes):
                continue
            dated = self.engine.evaluate(dict(facts, requested_date=day))
            if dated["decision"] != "search_slots" or site not in dated["locations_by_provider"].get(provider, []):
                continue
            arrival = dated["arrival_by_location"][site]
            if start - timedelta(minutes=arrival) < self.now:
                continue
            slot.update(starts_at=start, visit_type=visit, slot_type=plan["slot_type"],
                        arrival_minutes=arrival)
            options.append(slot)
        # Keep the last APP first, then prefer the last clinic and earliest time.
        options.sort(key=lambda s: (plan["eligible_provider_ids"].index(s["provider_id"]),
                                    s["location_id"] != last_site, s["starts_at"]))
        return options

    def _evaluate(self, facts):
        return self.engine.evaluate(facts)

    def _review(self, intent, answers):
        facts, old, last_site = self._facts(intent, answers)
        # Under-12 patients are referral-only. Never create a clinic case for them.
        dob = facts["date_of_birth"]
        today = self.now.date()
        years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        age_check = self.engine.check_age(years)
        if age_check.get("booking_allowed") is False:
            return age_check
        plan = self._evaluate(facts)
        if (intent == "refill" and answers.get("medicine") is None
                and plan["decision"] == "case" and "refill" in plan["rules_triggered"]):
            return ask("medicine", "Which medicine do you need refilled?")
        if plan["decision"] == "search_slots":
            if old and intent != "reschedule":
                # Show the existing booking rather than duplicating it.
                return {"decision":"existing_visit", "appointment":old}
            plan["slots"] = self._options(plan, facts, old, last_site)
        if old and intent in ("reschedule", "cancel"):
            plan["appointment"] = old
        return plan

    def triage_unverified(self, intent=None, **answers):
        # Use only caller reports. Never read the chart or prepare a database change.
        symptoms = answers.get("symptoms")
        recent = answers.get("recent_surgery")
        concern = (answers.get("has_symptoms") is True
                   or answers.get("worsening_or_cannot_wait") is not None
                   or answers.get("new_injury") is True
                   or answers.get("injury_days_ago") is not None
                   or answers.get("injury_source") is not None)
        plan = self.engine.check_triage(intent, symptoms, recent, concern)
        if plan["decision"] != "continue":
            return plan
        if intent == "guardian_delegate":
            raise PermissionError(GUARDIAN_REPLY)
        raise PermissionError("Verify patient first.")

    def preview(self, intent=None, **answers):
        self.discard_offer()
        if not self.patient_id:
            return self.triage_unverified(intent, **answers)
        symptoms = answers.get("symptoms")
        if intent not in SUPPORTED_INTENTS or self.engine.check_emergency(symptoms)["decision"] != "continue":
            # Check the chart before asking the caller to clarify an unknown code.
            dates = [s["surgery_date"] for s in db.get_surgeries(self.cursor, self.patient_id)]
            post_op = self.engine.check_post_op(dates, self.now.date(), answers.get("recent_surgery"))
            return self.engine.check_triage(intent, symptoms, post_op)
        # A null placeholder for a chart field supplies no data. Always use the chart.
        answers = {key: value for key, value in answers.items()
                   if value is not None or key not in Request.model_fields}
        if intent == "guardian_delegate":
            self._require_linked_guardian()
        plan = self._review(intent, answers)
        # Save a separate copy so editing a displayed offer cannot change permission.
        if plan["decision"] in ("search_slots", "cancel", "case", "flag_unknown"):
            self._pending = deepcopy((intent, answers, plan))
        return plan

    def confirm(self, *, confirmed=False, slot_id=None, reply=None):
        # Confirmation is single-use. A failed attempt needs a fresh preview.
        pending = self._pending
        self.discard_offer()
        if not pending or not self.patient_id:
            raise PermissionError("Preview and confirm the action first.")
        intent, answers, shown = pending
        # Use the saved proposal, not a caller-provided flag, to require a literal yes.
        if intent == "guardian_delegate" or shown.get("requires_exact_yes"):
            if reply != "yes":
                raise PermissionError("No request sent.")
        elif confirmed is not True:
            raise PermissionError("Preview and confirm the action first.")
        pid = self.patient_id

        # The transaction commits all changes together. An exception rolls back
        # every change, including a slot that was temporarily reserved.
        with self.cursor.connection.transaction():
            db.lock_patient(self.cursor, pid)
            if intent == "guardian_delegate":
                self._require_linked_guardian()
            else:
                self.require_verified()
            plan = self._review(intent, answers)
            if plan["decision"] != shown["decision"]:
                raise ValueError("Decision changed. Review again.")
            if plan["decision"] == "search_slots":
                slot = next((s for s in plan["slots"] if s["id"] == slot_id), None)
                if not slot or slot not in shown["slots"]:
                    raise ValueError("Choose a currently available offered slot.")
                if intent == "reschedule":
                    if plan["appointment"] != shown["appointment"]:
                        raise ValueError("Appointment changed.")
                    return db.reschedule_appointment(self.cursor, pid, plan["appointment"], slot)
                return db.book_appointment(self.cursor, pid, answers["body_part"], slot, self.now)
            if plan != shown or slot_id is not None:
                raise ValueError("Review the updated decision.")
            if plan["decision"] == "cancel":
                return db.cancel_appointment(self.cursor, pid, plan["appointment"])
            if plan["decision"] in ("case","flag_unknown"):
                refill = intent == "refill" and "refill" in plan["rules_triggered"]
                category = plan["rules_triggered"][0]
                if category in ("records_referral_forms", "after_hours"):
                    category = intent
                medicine = answers["medicine"] if refill else None
                days = answers["days_left"] if refill else None
                return db.create_case(self.cursor, pid, category, plan, self.now, medicine, days)
            raise PermissionError("This decision does not permit a database change.")
