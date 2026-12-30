"""Deterministic routing for fictional clinic requests. No database or model calls."""
from __future__ import annotations

import argparse
import calendar
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

GUARDIAN_REPLY = "A parent or guardian needs to take part. Can one join us now?"

# Only these requests enter clinic routing. Identification stays in the sign-in flow.
SUPPORTED_INTENTS = frozenset({
    "book", "follow_up", "cancel", "reschedule", "insurance",
    "guardian_delegate", "billing_amount", "records", "referral", "forms",
    "records_referral_forms", "refill", "surgery_time", "vendor", "imaging_result",
    "denial_or_prior_auth", "personal_injury", "pharmacy_or_other_office",
    "post_op_concern", "work_injury",
})


# Read the clinic policies from the JSON file in the project folder.
def load_rules() -> dict:
    path = Path(__file__).resolve().parents[1] / "database" / "clinic_rules.json"
    return json.loads(path.read_text(encoding="utf-8"))


# Count calendar months correctly, including short months and leap years.
def months_before(day: date, months: int) -> date:
    year, index = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, index + 1, min(day.day, calendar.monthrange(year, index + 1)[1]))


class Request(BaseModel):
    """Normalized facts about one request. None means the answer is unknown."""
    model_config = ConfigDict(extra="forbid")
    intent: Optional[str] = None
    now: Optional[datetime] = None
    date_of_birth: Optional[date] = None
    age: Optional[StrictInt] = Field(None, ge=0)
    guardian_confirmed: Optional[StrictBool] = None
    symptoms: Optional[list[Optional[str]]] = None
    has_symptoms: Optional[StrictBool] = None
    surgery_dates: Optional[list[Optional[date]]] = None
    recent_surgery: Optional[StrictBool] = None
    worsening_or_cannot_wait: Optional[StrictBool] = None
    body_part: Optional[str] = None
    # Specific visit reasons are separate from the caller's own suspicions.
    problem: Optional[Literal[
        "fracture", "wrist_fracture", "hand_fracture", "finger_fracture",
        "elbow_fracture", "forearm_fracture", "shoulder_fracture",
        "joint_replacement", "knee_replacement", "hip_replacement",
        "shoulder_replacement", "sports_knee", "long_term_foot", "long_term_ankle",
    ]] = None
    suspected_problem: Optional[Literal["fracture", "joint_replacement"]] = None
    # "still_unsure" means we already asked once. It is never saved to the chart.
    new_injury: Optional[Union[StrictBool, Literal["uncertain", "still_unsure"]]] = None
    injury_source: Optional[Literal["work", "personal_injury", "car_accident", "other"]] = None
    injury_days_ago: Optional[StrictInt] = Field(None, ge=0)
    functional_problem: Optional[StrictBool] = None
    pain_days: Optional[StrictInt] = Field(None, ge=0)
    last_visit_date: Optional[date] = None
    treating_surgeon_id: Optional[str] = None
    last_app_id: Optional[str] = None
    requested_provider_id: Optional[str] = None
    existing_appointment_id: Optional[str] = None
    existing_provider_id: Optional[str] = None
    requested_date: Optional[date] = None
    location_ids: Optional[list[str]] = None
    has_imaging: Optional[StrictBool] = None
    imaging_date: Optional[date] = None
    imaging_body_part: Optional[str] = None
    needs_films: Optional[StrictBool] = None
    insurance: Optional[Literal["in_network", "public_out_of_network", "other_out_of_network",
                                "unlisted_plan", "inactive_or_pending_eligibility"]] = None
    days_left: Optional[StrictInt] = Field(None, ge=0)
    prescriber_id: Optional[str] = None
    deadline_stated: Optional[StrictBool] = None
    is_legal_request: Optional[StrictBool] = None


# Build a decision dictionary and record which rules led to it.
def result(decision, *rules, **fields):
    return {"decision": decision, "rules_triggered": list(rules), **fields}


# Ask for one missing fact before making a decision.
def ask(field, question):
    return result("ask", field, missing_field=field, question=question)


def front_desk_review(reason):
    # This is a proposal only. The caller must type exactly yes to send it.
    return result("case", reason, queue_id="front_desk", urgency="routine",
                  requires_exact_yes=True)


class RuleEngine:
    # Store the rules and map surgeon names to their database IDs.
    def __init__(self, rules=None):
        self.rules = load_rules() if rules is None else rules
        self.zone = ZoneInfo(self.rules["timezone"])
        self.providers = {"prov_" + name.split()[-1].lower(): policy
                          for name, policy in self.rules["providers"].items()}

    # Use New York time and the fixed demo clock when no time is supplied.
    def clock(self, now=None):
        if now is None:
            now = datetime.fromisoformat(self.rules["demo_time"])
        return now.astimezone(self.zone) if now.tzinfo else now.replace(tzinfo=self.zone)

    # Send an unresolved policy to the front desk instead of guessing.
    def unknown(self, reason, **extra):
        rule = self.rules["unknown_rule"]
        return result("flag_unknown", reason, queue_id=rule["queue"], urgency=rule["urgency"],
                      action="create_case", **extra)

    # Refer children under 12 and require Dr. Ram and a guardian for minors.
    def check_age(self, age: int) -> dict:
        if type(age) is not int or age < 0:
            raise ValueError("Age must be a nonnegative integer")
        policy = self.rules["age"]
        if age < policy["min_age"]:
            return result(policy["under_12_decision"], "min_age", booking_allowed=False,
                          referral_target=policy["under_12_referral_target"])
        if age <= policy["minor_max_age"]:
            return result("minor", "minor_provider", provider=policy["minor_provider"],
                          guardian_required=policy["guardian_required_for_minors"])
        return result("adult", "adult", guardian_required=False)

    @staticmethod
    def symptom_code(value):
        # Accept spaced codes like "Chest Pain" as well as "chest_pain".
        code = "_".join(value.lower().replace(",", " ").split())
        if code in ("cold_limb", "blue_limb"):
            return "cold_blue_limb"
        # The older rule name is just a label. It never proves recent surgery.
        if code in ("hot_swollen_calf", "hot_and_swollen_calf"):
            return "hot_swollen_calf_post_op"
        return code

    # Check every symptom for emergency flags before any other routing.
    def check_emergency(self, symptoms: Optional[list[Optional[str]]], post_op=False) -> dict:
        flags = self.rules["emergency_flags"]
        ordinary = {"pain", "knee_pain", "shoulder_pain"}
        ordinary.update(self.rules["acute"]["functional_problems"])
        matched = []
        unknown = False
        for symptom in symptoms or ():
            if symptom is None:
                continue
            code = self.symptom_code(symptom)
            if code in flags:
                if code not in matched:
                    matched.append(code)
            elif code not in ordinary:
                # Keep checking. A later code may be an emergency.
                unknown = True
        if not matched:
            if unknown:
                return ask("symptoms", "I didn't recognize a symptom code. Please check the codes.")
            return result("continue", matched_flags=[])
        rule = self.rules["emergency"]
        response = result("emergency", "emergency", action=rule["action"],
                          booking_allowed=False, matched_flags=matched)
        # When both rules apply, emergency services come first and nurse triage follows.
        if post_op:
            response["queue_id"] = rule["also_transfer_if_within_post_op_window"]
            response["rules_triggered"].append("post_op")
        return response

    def check_triage(self, intent, symptoms, post_op, other_concern=False):
        # An unfamiliar word can wait. Emergency and post-op routing come first.
        check = self.check_emergency(symptoms, post_op)
        if check["decision"] == "emergency":
            return check
        # Missing intent must never hide recent surgery or start a booking.
        # Scheduling already routes recent surgery to nursing. Don't ask for
        # age or booking details first. Unrelated administrative work stays separate.
        scheduling = intent in ("book", "follow_up", "reschedule")
        needs_triage = scheduling or intent not in SUPPORTED_INTENTS or any(symptoms or ()) or other_concern
        if intent == "post_op_concern" or (post_op is True and needs_triage):
            return result("transfer", "post_op", queue_id=self.rules["live_transfers"]["post_op_concern"])
        if intent is None or not intent.strip():
            return ask("intent", "What can I help you with today?")
        if intent not in SUPPORTED_INTENTS:
            return result("unsupported", "unsupported_intent")
        # Ask about outside surgery before asking the caller to clarify a code.
        if check["decision"] == "ask" and post_op is None:
            return ask("recent_surgery", self.rules["symptoms"]["questions"][0])
        return check

    # Check for surgery within the last 90 days, including day 90.
    def check_post_op(self, surgery_dates, today, recent_surgery=None):
        """Future operations do not count. Unknown history stays unknown."""
        window = self.rules["post_op"]["window_days"]
        past = [day for day in surgery_dates or () if day is not None and day <= today]
        if recent_surgery or any((today - day).days <= window for day in past):
            return True
        # An old chart entry cannot rule out recent surgery elsewhere.
        if recent_surgery is False:
            return False
        return None

    # Treat patients returning after three years as new patients.
    def classify_patient(self, last_visit_date, today):
        years = self.rules["patient_classification"]["new_if_not_seen_years"]
        if last_visit_date and last_visit_date > today:
            raise ValueError("Last visit cannot be in the future")
        return "new" if not last_visit_date or last_visit_date <= months_before(today, years * 12) else "established"

    # Check weekends and the holiday calendar for the requested clinic.
    def open_day(self, day, location=None):
        closed = self.rules["closed_dates"]
        sites = [location] if location else closed
        return day.weekday() < 5 and any(day.isoformat() not in closed[site] for site in sites)

    # Skip weekends and full clinic closures when calculating case deadlines.
    def business_date(self, day, count):
        while count:
            day += timedelta(days=1)
            if self.open_day(day):
                count -= 1
        return day.isoformat()

    # Turn selected transfers into next-business-day cases after closing.
    def check_after_hours(self, queue, now):
        policy = self.rules["after_hours"]
        hours = self.rules["hours"]["fri" if now.weekday() == 4 else "mon_thu"]
        start, end = map(time.fromisoformat, hours.split("-"))
        if queue in policy["routine_case_next_business_day"] and (
            not self.open_day(now.date()) or not start <= now.time() < end
        ):
            return result("case", "after_hours", queue_id=queue, urgency="routine",
                          due_date=self.business_date(now.date(), 1))
        return result("transfer", "live_transfer", queue_id=queue)

    # Choose a staff queue and urgency for administrative requests.
    def route_case(self, request, now):
        category = request.intent
        if category in ("records", "referral", "forms"):
            category = "records_referral_forms"
        config = self.rules["cases"].get(category)
        if not config:
            return result("unsupported", "unsupported_intent")
        if category == "guardian_delegate" and request.guardian_confirmed is not True:
            # The queue identifies the destination. An "ask" cannot create a case.
            return result("ask", "guardian_confirmed", missing_field="guardian_confirmed",
                          question=GUARDIAN_REPLY, queue_id=config["queue"])
        outcome = result("case", category, queue_id=config["queue"], urgency="routine")
        # A refill becomes urgent when fewer than three days remain.
        if category == "refill":
            if request.days_left is None:
                return ask("days_left", "How many days of medication do you have left?")
            if request.days_left < config["urgent_if_days_left_lt"]:
                outcome["urgency"] = "urgent"
            outcome["provider_id"] = request.prescriber_id
        # A caller-stated deadline makes a records or forms case urgent.
        elif category == "records_referral_forms":
            if request.deadline_stated is None:
                return ask("deadline_stated", "Is there a deadline for this request?")
            if request.is_legal_request is None:
                return ask("is_legal_request", "Is this a legal request?")
            outcome["is_legal_request"] = request.is_legal_request
            if request.deadline_stated and config["urgent_if_caller_states_deadline"]:
                outcome["urgency"] = "urgent"
            else:
                outcome["due_date"] = self.business_date(now.date(), config["business_days"])
        # Route imaging questions to staff without interpreting the result.
        elif category == "imaging_result":
            outcome["provider_id"] = request.treating_surgeon_id
        return outcome

    # Ask how the injury happened before considering an acute appointment.
    def check_injury_source(self, source, now):
        if source is None:
            return ask("injury_source", "Was this related to work, personal injury or a car accident?")
        if source == "other":
            return None
        key = "work_injury" if source == "work" else "personal_injury"
        return self.check_after_hours(self.rules["live_transfers"][key], now)

    # Check injury age, pain duration and whether the injury limits function.
    def check_acute_eligibility(self, request):
        policy = self.rules["acute"]
        if request.injury_days_ago is None:
            return ask("injury_days_ago", "How many days ago did this happen?")
        if (request.injury_days_ago > policy["injury_within_days"] or
                (request.pain_days is not None and request.pain_days > policy["exclude_pain_over_weeks"] * 7)):
            return False
        limited = any(self.symptom_code(s) in policy["functional_problems"]
                      for s in request.symptoms or () if s is not None)
        if not limited:
            if request.functional_problem is None:
                return ask("functional_problem", "How is the injury affecting movement or function?")
            if request.functional_problem is False:
                return False
        if request.pain_days is None:
            return ask("pain_days", "How many days have you had pain for this problem?")
        return True

    # Ask about surgery first, then check whether symptoms are getting worse.
    def check_symptoms(self, request, post_op):
        policy = self.rules["symptoms"]
        if post_op is None:
            return ask("recent_surgery", policy["questions"][0])
        if request.worsening_or_cannot_wait is None:
            return ask("worsening_or_cannot_wait", policy["questions"][1])
        if request.worsening_or_cannot_wait:
            route = policy["worsening_or_cannot_wait"]
            return result(route["decision"], "worsening", queue_id=route["queue_id"],
                          urgency=route["urgency"], provider_id=request.treating_surgeon_id)
        return None

    # Check coverage before recommending an appointment search.
    def check_insurance(self, insurance):
        if insurance is None:
            return ask("insurance", "Which insurance plan and eligibility status should we check?")
        if insurance == "in_network":
            return None
        if self.rules["insurance"][insurance] == "decline_insurance":
            return result("decline_insurance", insurance, booking_allowed=False)
        return self.unknown(insurance)

    # Choose a surgeon or care team based on age, specialty and prior visits.
    def select_provider(self, request, minor, acute):
        part = request.body_part
        scope = request.problem or part
        if not request.problem and request.suspected_problem == "joint_replacement":
            scope = "joint_replacement"
        if scope == "joint_replacement":
            scope = part + "_replacement"
        # A specific reason must agree with the body part being scheduled.
        if request.problem and scope not in self.rules["unresolved_scopes"]:
            if scope.endswith(("_fracture", "_replacement")) and scope != part and not scope.startswith(part + "_"):
                return ask("problem", "Which body part and visit reason should we use?")
            if scope == "sports_knee" and part != "knee":
                return ask("problem", "Is this a sports-related knee visit?")
        if minor:
            name = self.rules["age"]["minor_provider"]
            provider = "prov_" + name.split()[-1].lower()
            if acute:
                return self.unknown("minor_app_acute", offer_provider_id=provider)
            return [provider]
        if scope == "fracture" and part and part != "fracture":
            scope = part + "_fracture"
        if scope in self.rules["unresolved_scopes"]:
            return self.unknown(scope)
        # The foot and ankle cutoff is provisional and separate from acute eligibility.
        if scope in ("foot", "ankle", "acute_foot", "acute_ankle"):
            policy = self.rules["open_questions"]["foot_ankle_cutoff"]
            if request.injury_days_ago is None or request.injury_days_ago > 7 * policy["injury_within_weeks"]:
                return self.unknown("foot_ankle_cutoff")
            scope = "acute_" + scope.split("_")[-1]
        if scope in ("hand_fracture", "finger_fracture"):
            scope = scope.split("_")[0]
        # Keep an existing knee patient with Dr. Kim for continuity.
        if scope == "knee" and request.treating_surgeon_id == "prov_kim":
            scope = "existing_kim_knee"
        candidates = [pid for pid, spec in self.providers.items()
                      if scope in spec["scope"] and scope not in spec.get("excludes", [])]
        if scope == "sports_knee" and not acute:
            candidates.append("prov_sam")
        if not candidates:
            return self.unknown("unresolved_scope")
        if request.treating_surgeon_id in candidates:
            candidates.remove(request.treating_surgeon_id)
            candidates.insert(0, request.treating_surgeon_id)
        team = self.rules["care_teams"][candidates[0]]
        if acute:
            return list(team)
        # A returning patient can see their last APP or the other APP on that team.
        if request.intent == "follow_up" and request.last_app_id in team and request.treating_surgeon_id == candidates[0]:
            return [request.last_app_id] + [pid for pid in team if pid != request.last_app_id]
        return candidates

    # Check imaging dates and the body part, including Dr. Mia’s six-month rule.
    def check_imaging(self, request, provider, visit, day, today):
        surgeon = next((pid for pid, team in self.rules["care_teams"].items() if provider in team), provider)
        limit = self.providers[surgeon].get("requires_imaging_months")
        if not limit and request.needs_films is not None:
            return request.needs_films
        if not limit and visit != "new":
            return False
        if request.imaging_date is None and request.has_imaging is not False:
            return ask("imaging_date", "Do you have imaging for this problem? If so, when was it taken?")
        months = limit or self.rules["imaging"]["bring_within_months"]
        usable = (request.has_imaging is not False and request.imaging_date is not None
                  and request.imaging_body_part in (None, request.body_part)
                  and months_before(day, months) <= request.imaging_date <= today)
        if limit and not usable:
            return result("case", "spine_imaging", queue_id="provider_staff", provider_id=surgeon, urgency="routine")
        return request.needs_films is True or not usable

    # Filter sites by provider, travel limits, X-ray access and holiday staffing.
    def select_location(self, provider, day, requested, films):
        sites = self.rules["provider_locations"][provider]
        crew = self.rules["skeleton_crew"]
        if day and day.strftime("%A") in self.providers.get(provider, {}).get("blocked_weekdays", []):
            return []
        eligible = []
        for site in sites:
            if requested is not None and site not in requested:
                continue
            if films and not self.rules["locations"][site[4:].title()]["xray"]:
                continue
            if day and not self.open_day(day, site):
                continue
            if day and crew["start"] <= str(day) <= crew["end"] and (
                site != crew["location_id"] or provider not in crew["providers"]
            ):
                continue
            eligible.append(site)
        return eligible

    # Apply arrival rules in order. On-site imaging has first priority.
    def calculate_arrival(self, location, visit, films):
        applies = {"imaging_at_clinic": films, "south_all": location == "loc_south",
                   "new": visit == "new", "established": visit != "new"}
        key = next(k for k in self.rules["arrival_precedence"] if applies[k])
        return self.rules["arrival_minutes"][key]

    # Run the rules in order and stop as soon as a decision is reached.
    def evaluate(self, request: Request | dict) -> dict:
        """Return one next step. A search recommendation never confirms a booking."""
        q = Request.model_validate(request)
        now = self.clock(q.now)
        today = now.date()
        post_op = self.check_post_op(q.surgery_dates, today, q.recent_surgery)
        injury_details = q.injury_days_ago is not None or q.injury_source is not None
        injury = q.new_injury is True or (injury_details and q.new_injury is None)
        symptoms = q.has_symptoms is True or any(q.symptoms or ()) or q.worsening_or_cannot_wait is not None
        triage = self.check_triage(q.intent, q.symptoms, post_op, symptoms or injury or injury_details)
        if triage["decision"] != "continue":
            return triage
        suspected_fracture = q.suspected_problem == "fracture" and not q.problem
        # A stated work or accident source still determines the correct intake team.
        if q.injury_source in ("work", "personal_injury", "car_accident") and (
            suspected_fracture or q.new_injury == "still_unsure"
        ):
            return self.check_injury_source(q.injury_source, now)
        if q.new_injury is False and injury_details and q.worsening_or_cannot_wait is not True:
            return ask("new_injury", "You mentioned an injury and also said there was none. Was there a new injury?")
        # A known injury follows the injury pathway before ordinary symptom questions.
        if injury and not (suspected_fracture and q.worsening_or_cannot_wait is True):
            source = self.check_injury_source(q.injury_source, now)
            if source:
                return source
        if symptoms and (not injury or suspected_fracture):
            outcome = self.check_symptoms(q, post_op)
            if outcome:
                return outcome

        # Route calls such as pharmacy and authorization requests to the correct queue.
        if q.intent in self.rules["live_transfers"]:
            return self.check_after_hours(self.rules["live_transfers"][q.intent], now)
        # A general plan question can be answered without a patient lookup.
        if q.intent == "insurance":
            if q.insurance in ("in_network", "public_out_of_network", "other_out_of_network"):
                return result("answer", "network_status", in_network=q.insurance == "in_network")
            return self.check_insurance(q.insurance)
        if q.intent in ("cancel", "reschedule") and not q.existing_appointment_id:
            return ask("existing_appointment_id", "Which appointment do you mean?")
        # A cancellation needs an appointment ID and does not require a slot search.
        if q.intent == "cancel":
            return result("cancel", "release_slot", appointment_id=q.existing_appointment_id, operation="cancel")
        if q.intent not in ("book", "reschedule", "follow_up"):
            return self.route_case(q, now)

        age = q.age
        # Calculate age from the date of birth, accounting for this year’s birthday.
        if q.date_of_birth:
            dob = q.date_of_birth
            calculated = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
            if calculated < 0 or (age is not None and age != calculated):
                return ask("date_of_birth", "Could you confirm the date of birth?")
            age = calculated
        if age is None:
            return ask("age", "How old is the patient?")
        age_result = self.check_age(age)
        if age_result.get("booking_allowed") is False:
            return age_result
        minor = age_result["decision"] == "minor"
        if minor and age_result["guardian_required"] and not q.guardian_confirmed:
            return ask("guardian_confirmed", "Can a parent or guardian participate?")
        if suspected_fracture:
            return front_desk_review("suspected_fracture")
        # A body part is needed to select the appropriate specialty.
        if not q.body_part:
            return ask("body_part", "What problem would you like to be seen for?")
        insurance = self.check_insurance(q.insurance)
        if insurance:
            return insurance
        # Clarify the current problem without restarting intake for a reschedule.
        if q.intent in ("book", "follow_up") and not injury:
            if q.new_injury == "uncertain" or (q.new_injury is None and symptoms):
                return ask("new_injury", "Did this start after a fall, accident or another injury?")
            if not symptoms and q.has_symptoms is None:
                return ask("has_symptoms", "Are you reporting symptoms?")
        acute = self.check_acute_eligibility(q) if injury else False
        if isinstance(acute, dict):
            return acute
        return self.scheduling_plan(q, now, minor, acute)

    # Prepare search criteria only. No appointment is created or changed here.
    def scheduling_plan(self, q, now, minor, acute):
        today = now.date()
        day = q.requested_date
        if day and day < today:
            return ask("requested_date", "What current or future date would work?")
        status = self.classify_patient(q.last_visit_date, today)
        visit = "new" if status == "new" else ("follow_up" if q.intent == "follow_up" or q.treating_surgeon_id else "evaluation")
        # A new patient cannot use a short APP follow-up slot.
        if status == "new" and q.intent == "follow_up":
            q = q.model_copy(update={"intent": "book"})
        candidates = self.select_provider(q, minor, acute)
        if isinstance(candidates, dict):
            if q.new_injury == "still_unsure" and candidates["decision"] == "flag_unknown":
                return front_desk_review("uncertain_injury")
            return candidates
        # Keep the same provider when moving an existing appointment.
        if q.intent == "reschedule":
            if not q.existing_provider_id:
                return ask("existing_provider_id", "Who is the appointment with?")
            if q.existing_provider_id not in self.rules["provider_locations"] or (minor and q.existing_provider_id not in candidates):
                return self.unknown("reschedule_provider_conflict")
            if q.existing_provider_id not in candidates:
                return self.unknown("reschedule_scope_conflict")
            candidates = [q.existing_provider_id]
        if acute:
            # Acute slots can only be offered on the same day after release time.
            if day and day != today:
                return ask("requested_date", "Acute appointments are same-day only. Can you come today?")
            day = today
            if now.time() < time.fromisoformat(self.rules["acute"]["release_time"]):
                return result("wait", "acute_release", release_time=self.rules["acute"]["release_time"])
            closing = self.rules["hours"]["fri" if day.weekday()==4 else "mon_thu"].split("-")[1]
            if not self.open_day(day) or now.time() >= time.fromisoformat(closing):
                return self.unknown("acute_outside_hours")
        films = self.check_imaging(q, candidates[0], visit, day or today, today)
        if isinstance(films, dict):
            return films
        # West has no X-ray. A West-only caller who needs films goes to the front desk.
        if films and q.location_ids and set(q.location_ids) == {"loc_west"}:
            return self.check_after_hours(self.rules["imaging"]["needs_films_west_only"], now)
        sites = {}
        for provider in candidates:
            allowed = self.select_location(provider, day, q.location_ids, films)
            if acute and visit == "new":
                allowed = [s for s in allowed if s[4:].title() in self.rules["acute"]["new_patient_locations"]]
            if allowed:
                sites[provider] = allowed
        if not sites:
            return ask("requested_date_or_location", "Could you consider another day or location?")
        locations = list(dict.fromkeys(l for group in sites.values() for l in group))
        arrivals = {l:self.calculate_arrival(l, visit, films) for l in locations}
        reasons = ["provider_scope", status, "acute" if acute else "regular"]
        if minor:
            reasons.append("guardian")
        if films:
            reasons.append("needs_films")
        # Mention an existing visit so the caller can avoid a duplicate booking.
        if q.existing_appointment_id:
            reasons.append("mention_existing_visit")
        if q.intent == "reschedule":
            reasons.append("reschedule_same_provider")
        # Explain a specialty mismatch and offer the front desk.
        if q.requested_provider_id and q.requested_provider_id not in candidates:
            reasons.extend(self.rules["wrong_surgeon"])
        slot_type = "acute" if acute else ("follow_up" if candidates[0].startswith("app_") else "routine")
        return result("search_slots", *reasons, operation="reschedule" if q.intent=="reschedule" else "new",
                      appointment_id=q.existing_appointment_id, eligible_provider_ids=list(sites),
                      eligible_location_ids=locations, locations_by_provider=sites,
                      visit_type=visit, slot_type=slot_type, date=day.isoformat() if day else None,
                      visit_minutes=self.rules["patient_classification"]["visit_minutes"][visit],
                      arrival_minutes=next(iter(arrivals.values())) if len(set(arrivals.values()))==1 else None,
                      arrival_by_location=arrivals)


# Run the demonstration only when this file is started directly.
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run a fictional clinic request from a JSON object.")
    parser.add_argument("request", nargs="?", help="JSON object, or omit for examples")
    args = parser.parse_args()
    engine = RuleEngine()
    examples = [
        {"symptoms": ["knee_pain", "chest_pain"]},
        {"intent": "book", "age": 10},
        {"symptoms": ["shoulder_pain"], "surgery_dates": ["2026-12-01"]},
        {"intent": "book", "age": 30, "body_part": "knee", "has_symptoms": False,
         "has_imaging": False, "insurance": "in_network"},
    ]
    for item in ([json.loads(args.request)] if args.request else examples):
        print(json.dumps({"request": item, "result": engine.evaluate(item)}, indent=2))
