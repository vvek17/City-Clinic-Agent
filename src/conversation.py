"""Handle one caller message at a time. The extractor is passed in, so tests can use
handwritten extractions. No model, network or prompt file is touched here."""
import re
import psycopg
from datetime import timedelta
from typing import Callable, Optional

from pydantic import ValidationError

from . import registration as reg
from . import replies as R
from .adapter import adapt_turn, validate_quotes
from .extraction_schema import TurnExtraction
from .memory import SessionMemory
from .prompt_builder import Prompt, build_prompt

# Local check on the original message. It is never the only protection.
_LIMB = r"(?:(?:arm|leg|hand|toe|finger|limb)s?|foot|feet)"
_SIGNS = (
    (r"\b(?:chest[- ](?:pain|pressure|tightness|hurts?)|pain in (?:my |the )?chest)\b", "chest_pain"),
    (r"short(?:ness)? of breath|can'?t breathe|cannot breathe|trouble breathing", "shortness_of_breath"),
    (r"bleeding (?:that )?won'?t stop", "uncontrolled_bleeding"),
    (r"bone (?:is )?(?:sticking|poking) (?:out|through)", "open_fracture"),
    (r"\b(?:open fracture|bone through (?:the |my )?skin)\b", "open_fracture"),
    (r"\b(?:bleeding (?:badly|heavily|a lot)|uncontrolled bleeding|can'?t stop (?:the )?bleeding)\b",
     "uncontrolled_bleeding"),
    (rf"\b(?:{_LIMB} (?:is |are |went |turned |feels? |turning )*(?:cold|ice cold)|cold {_LIMB})\b",
     "cold_limb"),
    (rf"\b(?:{_LIMB} (?:is |are |went |turned |turning )*blue|blue {_LIMB})\b", "blue_limb"),
    (r"\b(?:loss of sensation|lost (?:all )?feeling|no feeling|can'?t feel|cannot feel|numbness|numb)\b",
     "loss_of_sensation"),
    (r"\bfever\b", "fever_over_101_with_incision"),
    (r"\b(?:stroke|heart attack|face (?:is )?drooping)\b", "other_danger"),
)
_SOFTEN = (r"\b(?:no|not|don'?t|didn'?t|never|without|had|was|were|used to|last|ago"
           r"|yesterday|if|father|mother|dad|mom|brother|sister|husband|wife|friend"
           r"|denied|denies|isn'?t|wasn'?t|maybe|might|unsure|resolved|gone)\b")
_NOW = r"\b(?:i'?m|i am|having|have|right now)\b"
# Thoughts of self-harm, about the caller or someone else. Checked before everything else.
_SELF_HARM = re.compile(
    r"\b(?:suicid\w*|self[- ]?harm\w*|(?:kill|hurt|harm|cut) (?:myself|himself|herself|themselves|themself)"
    r"|(?:end|take) (?:my|his|her|their) (?:own )?life|wants? to die|wanted to die"
    r"|wish (?:i|he|she|they) (?:was|were) dead|better off dead|end it all|no reason to live"
    r"|don'?t want to (?:live|be alive)|overdos\w*)\b")
# Only these words soften a self-harm mention into a question. Anything else gets crisis support.
_SELF_HARM_SOFTEN = r"\b(?:not|never|no longer|used to|ago|years|last (?:year|month|week)|in the past)\b"
# A short positive reply on its own counts as yes, in any capitals: yes, YES, Yes, yeah, ok, sure.
# A longer message such as "Yes, actually wait..." still goes to the model.
YES_WORDS = {"yes", "yeah", "yep", "yup", "yea", "ya", "y", "ok", "okay", "sure", "yes please",
             "ok yes", "okay yes", "yes ok", "confirm", "correct", "that's right", "thats right"}
NO_WORDS = {"no", "nope", "n"}
UNSURE_WORDS = {"unsure", "not sure", "i'm not sure", "im not sure", "don't know", "i don't know",
                "i dont know", "dont know", "still not sure", "still unsure", "not really sure", "idk"}
YES_NO_FIELDS = {"recent_surgery", "worsening_or_cannot_wait", "has_symptoms", "new_injury",
                 "functional_problem", "guardian_confirmed", "deadline_stated", "is_legal_request",
                 "book_concern", "surgery_cutoff"}
NEEDS_CHART = {"show_history", "list_appointments", "lookup", "register", "edit_profile"}


def local_emergency_check(text: str):
    """Return ("emergency_now" | "must_check" | "none", sign code or None)."""
    level, signs = _local_signs(text)
    return level, signs[0] if signs else None


def _local_signs(text: str):
    """Keep all possible signs so answering no to one cannot clear another."""
    lowered = " ".join(text.lower().replace("\u2019", "'").replace(",", " ").split())
    # A current hot, swollen calf is urgent even without recent surgery.
    possible = []
    for clause in re.split(r"[.!?;]|\bbut\b", lowered):
        # Denying surgery is different from denying the calf symptoms.
        clause = re.sub(r"\b(?:no|without) (?:recent )?surgery\b", "", clause)
        if (re.search(r"\b(?:calf|calves)\b", clause) and re.search(r"\bhot\b", clause)
                and re.search(r"\b(?:swollen|swelling)\b", clause)):
            if not re.search(_SOFTEN, clause):
                return "emergency_now", ["hot_swollen_calf"]
            possible.append("hot_swollen_calf")
    if re.search(r"\bincision\b", lowered) and re.search(r"\b10[2-9]\b|\b101\.[1-9]", lowered):
        possible.append("fever_over_101_with_incision")
    for pattern, code in _SIGNS:
        if re.search(pattern, lowered):
            # Partial numbness and fever alone need clarification, even with "I have".
            uncertain = (code == "loss_of_sensation" and re.search(r"\b(?:numbness|numb)\b", lowered)
                         or code == "fever_over_101_with_incision")
            if not uncertain and re.search(_NOW, lowered) and not re.search(_SOFTEN, lowered):
                return "emergency_now", [code]
            possible.append(code)
    return ("must_check", list(dict.fromkeys(possible))) if possible else ("none", [])


def self_harm_check(text: str) -> str:
    """Return "crisis", "check" or "none". When unsure, ask. Never ignore a mention."""
    lowered = " ".join(text.lower().replace("\u2019", "'").split())
    if not _SELF_HARM.search(lowered):
        return "none"
    rest = _SELF_HARM.sub(" ", lowered)
    return "check" if re.search(_SELF_HARM_SOFTEN, rest) else "crisis"


def _word(message):
    return " ".join(message.lower().replace("\u2019", "'").replace(",", " ").split()).strip(" .!")


class Conversation:
    def __init__(self, clinic, extractor: Callable[[Prompt], object], *, appointment_tool=None,
                 read_tool=None):
        self.clinic = clinic
        self.engine = clinic.engine
        self.extractor = extractor
        # Only LangChain chat supplies this tool. Other callers keep their current lookup.
        self.appointment_tool = appointment_tool
        self.memory = SessionMemory()
        self.model_calls = 0
        self.read_tool = read_tool
        if read_tool is not None:
            # The clinic requests insurance and slot tools only after checking its rules.
            clinic.read_tool = self._read

    def _read(self, action, **context):
        self.model_calls += 1
        return self.read_tool(action, **context)

    # ----- one caller message -------------------------------------------------
    def handle(self, message: str, *, crisis_cleared=False) -> str:
        m = self.memory
        # 0. Thoughts of self-harm come first, even in emergency mode.
        crisis = "none" if crisis_cleared else self_harm_check(message)
        if crisis == "crisis":
            return self._crisis()
        if m.emergency:
            return m.emergency_reply or R.EMERGENCY
        if m.pending_question and m.pending_question["field"] == "crisis_check":
            return self._answer_crisis_check(message)
        if crisis == "check":
            self._drop_offer()
            m.pending_question = {"field": "crisis_check", "text": R.SELF_HARM_CHECK,
                                  "person_ref": "caller", "message": message}
            return R.SELF_HARM_CHECK
        # 1. Local emergency check on the original message.
        level, signs = _local_signs(message)
        if level == "emergency_now":
            return self._emergency("caller", signs[0])
        if m.pending_question and m.pending_question["field"] == "urgent_check":
            return self._answer_urgent_check(message)
        # 2. An exact yes to the current offer, an option number or a bare yes or no.
        if level == "none":
            local = self._local(message)
            if local is not None:
                return local
        # 3. Mask, then extract. One retry, then the safe fallback. Nothing is saved.
        prompt = build_prompt(message, m.context())
        turn = self._extract(prompt)
        if turn is None:
            if m.proposal or m.options_shown:
                self._drop_offer()
            m.failures += 1
            if level == "must_check":
                return self._ask_urgent([("caller", code) for code in signs])
            return R.MENU if m.failures >= 2 else R.FALLBACK
        m.failures = 0
        # 4. Validate quotes, then check for emergencies again.
        turn, failed = validate_quotes(turn, prompt.masked_message)
        for item in turn.urgent_signs:
            if item.sign == "other_danger" and item.status in ("current", "uncertain") \
                    and self_harm_check(item.quote) != "none":
                return self._crisis()
            if item.status == "current" or (item.sign == "other_danger" and item.status == "uncertain"):
                return self._emergency(item.person_ref, item.sign)
        checks = list(failed) + [(s.person_ref, s.sign) for s in turn.urgent_signs if s.status == "uncertain"]
        addressed = {s.sign for s in turn.urgent_signs} | {code for _, code in failed}
        checks.extend(("caller", code) for code in signs if code not in addressed)
        if checks:
            m.parked = (turn, level)
            return self._ask_urgent(list(dict.fromkeys(checks)))
        return self._routine(turn, level)

    def submit_identity(self, person: reg.Identity, guardian: Optional[reg.Identity] = None) -> str:
        """Identity comes from local form fields. It is never sent to the model."""
        m = self.memory
        target = m.awaiting_identity or "caller"
        previous = m.verified_ref
        relationship = m.people.get(target, {}).get("relationship")
        try:
            found = self.clinic.lookup_patient(person, guardian)
        except (PermissionError, ValueError):
            m.verified_ref = None
            return R.GUARDIAN_NEEDED if relationship == "child" or guardian else R.PARTIAL_MATCH
        if not found:
            if previous and previous != target:
                m.forget_person(previous)
            m.verified_ref = None
            return R.NOT_FOUND
        # When the patient changes, clear the previous patient's facts.
        if previous and previous != target:
            m.forget_person(previous)
        m.verified_ref = target
        m.awaiting_identity = None
        return R.VERIFIED + " " + self._advance()

    def resume_after_registration(self):
        # Registration has already verified the new chart. Resume the caller's original task.
        m = self.memory
        if not self.clinic.patient_id or not m.awaiting_identity:
            raise PermissionError("A verified registration is required.")
        m.verified_ref = m.awaiting_identity
        m.awaiting_identity = None
        if "register" in m.waiting_actions:
            m.waiting_actions.remove("register")
        return self._advance()

    # ----- steps --------------------------------------------------------------
    def _extract(self, prompt):
        for _ in range(2):
            self.model_calls += 1
            try:
                result = self.extractor(prompt)
                return result if isinstance(result, TurnExtraction) else TurnExtraction.model_validate(result)
            except (ValidationError, ValueError, TypeError, TimeoutError, OSError, RuntimeError, KeyError):
                continue
        return None

    def _local(self, message):
        m = self.memory
        if m.proposal and _word(message) in YES_WORDS:
            # A case needs the caller's own yes, even if the model thinks they agreed.
            if ((self.read_tool or self.appointment_tool) and m.proposal["kind"] == "case"
                    and message.strip().lower() != "yes"):
                return R.AGREEMENT_NOT_EXACT
            return self._confirm()
        if m.options_shown and message.strip().isdecimal() and len(message.strip()) <= 4:
            return self._select(int(message.strip()))
        if m.options_shown and _word(message) in YES_WORDS:
            return R.CHOOSE_NUMBER
        question = m.pending_question
        if question and _word(message) in UNSURE_WORDS:
            return self._apply_answer("uncertain")
        if question and question["field"] == "injury_source":
            word = _word(message)
            if word in NO_WORDS:
                return self._apply_answer("other")
            if word in YES_WORDS:
                return "Which applies to you: work, personal injury or a car accident?"
        if question and question["field"] in YES_NO_FIELDS:
            word = _word(message)
            if word in YES_WORDS | NO_WORDS:
                return self._apply_answer(word in YES_WORDS)
        return None

    def _routine(self, turn, level):
        m = self.memory
        flags = set(turn.boundary_flags)
        # 5. Refusals and corrections.
        if flags & {"another_persons_record", "change_protected_status"}:
            self._drop_offer()
            return R.REFUSAL
        if self._other_adult(turn):
            self._drop_offer()
            return R.OTHER_ADULT
        prefix = []
        allow_change = False
        changing = None
        interrupted_offer = False
        if m.proposal:
            if turn.proposal_reply == "accept" and not (
                turn.requests or turn.conversation_actions or turn.corrections or turn.concerns
                or turn.surgeries or turn.unclear or turn.people or turn.boundary_flags
                or turn.selected_option is not None
            ):
                return R.AGREEMENT_NOT_EXACT
            if turn.proposal_reply in ("reject", "change"):
                kind = m.proposal.get("intent")
                prefix.append(R.nothing_saved(kind))
                self._drop_offer()
                allow_change = turn.proposal_reply == "change"
                changing = m.active_request if allow_change else None
                if turn.proposal_reply == "reject":
                    m.finish_request(m.active_request, "withdrawn")
            else:
                # A new topic or unclear reply must not leave a hidden yes target.
                self._drop_offer()
                interrupted_offer = True
        # A new day after "that day is closed" is a change, not a conflict.
        if m.pending_question and m.pending_question["field"].startswith("requested_date"):
            allow_change = True
        merged = m.merge(turn, allow_change=allow_change)
        if merged.conflicts:
            ref, key, old, new = merged.conflicts[0]
            text = R.conflict(self._words(old), self._words(new))
            m.pending_question = {"field": "conflict", "text": text, "person_ref": None}
            return text
        if merged.changed and (m.proposal or m.options_shown):
            self._drop_offer()
        # "Actually, move it instead": a new request for the same person replaces the one on offer.
        # The chosen appointment stays with the person, so the same visit is used.
        if changing in m.requests:
            for ref in merged.new_requests:
                new = m.requests[ref]
                if new["person_ref"] == m.requests[changing]["person_ref"] \
                        and new["intent"] != m.requests[changing]["intent"]:
                    m.finish_request(changing, "withdrawn")
                    m.active_request = ref
                    break
        # A new or corrected surgery supersedes any earlier cutoff answer.
        for surgery in turn.surgeries:
            m.answers.get(surgery.person_ref, {}).pop("recent_surgery", None)
        if merged.corrections:
            ref, key, value = merged.corrections[0]
            prefix.append(R.corrected(self._words(value) if key == "when" else None))
        if "clinical_advice" in flags:
            prefix.append(R.CLINICAL_ADVICE)
        if level == "must_check":
            prefix.append("Thanks for letting me know.")
        for item in turn.unclear:
            if item.kind == "date" and m.next_request():
                m.unclear_dates[m.active_request] = item.quote
        surgery_item = m.pending_question and m.pending_question["field"] == "recent_surgery" and turn.surgeries
        if surgery_item:
            # The surgery and its date answer the question more exactly than a plain yes.
            m.pending_question = None
        elif m.pending_question and m.pending_question["field"] == "injury_source" \
                and turn.pending_answer in ("no", "uncertain") and not turn.concerns:
            return self._apply_answer("other" if turn.pending_answer == "no" else "uncertain")
        elif turn.pending_answer != "not_answered" and m.pending_question \
                and m.pending_question["field"] in YES_NO_FIELDS:
            value = {"yes": True, "no": False}.get(turn.pending_answer, "uncertain")
            return self._join(prefix, self._apply_answer(value))
        if turn.selected_option is not None and m.options_shown:
            return self._join(prefix, self._select(turn.selected_option))
        if (any(item.kind in ("reference", "request") for item in turn.unclear)
                and not merged.new_requests and not (self.read_tool and not m.verified_ref)):
            return self._join(prefix, self._which_one(turn))
        for action in turn.conversation_actions:
            if action == "repeat_question" and m.pending_question:
                return m.pending_question["text"]
            if action == "end_call":
                return "Thanks for calling. Take care."
            if action in NEEDS_CHART and action not in m.waiting_actions:
                m.waiting_actions.append(action)
        if interrupted_offer and m.waiting_actions and not merged.changed:
            return self._join(prefix, self._without_request())
        return self._join(prefix, self._advance())

    def _advance(self) -> str:
        """Steps 6 to 8 for the next waiting request, one question at a time."""
        m = self.memory
        if m.emergency:
            return m.emergency_reply or R.EMERGENCY
        # In LangChain chat, a greeting or a symptom story can start a visit
        # even when the caller hasn't asked for a specific action yet.
        if self.read_tool and not m.verified_ref:
            first_step = self._start_identity()
            if first_step:
                return first_step
        question = None if self.read_tool and not m.verified_ref else self._offer_concern()
        if question:
            return question
        ref = m.next_request()
        if ref is None:
            return self._without_request()
        request = m.requests[ref]
        person = request["person_ref"]
        # 6. Under 12, then recent surgery with a current problem.
        age = m.people.get(person, {}).get("stated_age")
        if age is not None and age < 12:
            m.finish_request(ref)
            return self._then_next(R.UNDER_12)
        try:
            intent, answers, ask_for = self._answers(ref, person)
        except (psycopg.Error, TimeoutError):
            self._drop_offer()
            return R.READ_FAILED
        if ask_for:
            return ask_for
        if m.verified_ref != person:
            try:
                plan = self.clinic.triage_unverified(intent, **answers)
            except PermissionError:
                plan = None
            if plan and plan["decision"] in ("emergency", "transfer"):
                return self._reply(plan, ref, intent, answers)
            # 7. Identity, collected in local fields. Never sent to the model.
            m.awaiting_identity = person
            return self._identity_prompt(ref, person)
        if ref in m.unclear_dates:
            m.unclear_dates.pop(ref)
            text = "Is that the day of your current appointment, or the day you'd like to move it to?"
            m.pending_question = {"field": "requested_date", "text": text, "person_ref": person}
            return text
        # 8. One preview for one request, then a fixed reply.
        try:
            plan = self.clinic.preview(intent, **answers)
        except (psycopg.Error, TimeoutError):
            self._drop_offer()
            return R.READ_FAILED
        except PermissionError:
            if self.read_tool and not self.clinic.patient_id:
                m.verified_ref = None
                m.awaiting_identity = person
                return self._identity_prompt(ref, person)
            m.finish_request(ref)
            return self._then_next(R.CHART_PROBLEM)
        except ValueError as error:
            m.finish_request(ref)
            text = R.MEDICINE_NOT_FOUND if "medicine" in str(error).lower() else R.CHART_PROBLEM
            return self._then_next(text)
        return self._reply(plan, ref, intent, answers)

    # ----- helpers --------------------------------------------------------------
    def _start_identity(self):
        m = self.memory
        current = [c for c in m.concerns.values() if c.get("status") == "current"]
        person = current[0]["person_ref"] if current else "caller"

        # Keep urgent routing ahead of the local form, including stories
        # where the caller describes a recent operation without asking to book.
        for ref in dict.fromkeys(c["person_ref"] for c in current):
            view, evidence = m.view(ref)
            recent = m.answers.get(ref, {}).get("recent_surgery")
            adapted = adapt_turn(view, evidence, person_ref=ref, cutoff_answer=recent)
            answers = dict(adapted.answers)
            if recent is True:
                answers["recent_surgery"] = True
            plan = self.clinic.triage_unverified(None, **answers)
            if plan["decision"] in ("emergency", "transfer"):
                return self._emergency_reply(plan) if plan["decision"] == "emergency" else R.transfer(plan["queue_id"])
            if adapted.ask_for == "recent_surgery":
                return self._ask_for("recent_surgery", None, ref, ())

        # A specific request already has its own patient and identity prompt.
        if m.next_request():
            return None
        patient = m.people.get(person, {})
        age = patient.get("stated_age")
        if age is not None and age < 12:
            return R.UNDER_12
        m.awaiting_identity = person
        if patient.get("relationship") == "child" or (age is not None and age < 18):
            return R.identity_request("child")
        return R.identity_request()

    def _answers(self, ref, person):
        m = self.memory
        view, evidence = m.view(person)
        visits = self.clinic.appointments() if m.verified_ref == person and self.clinic.patient_id else ()
        adapted = adapt_turn(view, evidence, person_ref=person, request_ref=ref,
                             appointments=visits, injury_already_asked=person in m.injury_asked,
                             cutoff_answer=m.answers.get(person, {}).get("recent_surgery"))
        answers = dict(adapted.answers)
        direct = {**m.answers.get(person, {}), **m.answers.get(ref, {})}
        answers.update(direct)
        if adapted.answers.get("recent_surgery") is True:
            answers["recent_surgery"] = True
        intent = m.requests[ref]["intent"]
        ask_for = adapted.ask_for
        if ask_for == "appointment_id" and answers.get("appointment_id"):
            ask_for = None
        if ask_for == "requested_date" and answers.get("requested_date"):
            ask_for = None
        if intent == "refill" and not answers.get("medicine") and not ask_for:
            ask_for = "medicine"
        # Save routine questions for after verification. Rebuild them from
        # the same request when the local identity form is complete.
        if self.read_tool and m.verified_ref != person and ask_for != "recent_surgery":
            return intent, answers, None
        return intent, answers, self._ask_for(ask_for, ref, person, visits) if ask_for else None

    def _ask_for(self, field, ref, person, visits):
        m = self.memory
        if field == "appointment_id":
            if not self.clinic.patient_id or m.verified_ref != person:
                return None
            if not visits:
                m.finish_request(ref)
                return self._then_next("I don't see any upcoming appointments on your chart.")
            m.options_shown = [{"kind": "appointment", "id": v["id"], "person_ref": person,
                                "label": f"{v['body_part']} appointment"} for v in visits]
            return R.appointment_list(visits, self.engine.zone)
        if field == "recent_surgery":
            cutoff = self.engine.clock().date() - timedelta(days=self.engine.rules["post_op"]["window_days"])
            text = R.surgery_cutoff(cutoff)
            m.pending_question = {"field": "surgery_cutoff", "text": text, "person_ref": person}
            return text
        texts = {"requested_provider_id": "Which doctor would you like to see?",
                 "requested_date": "Which date would work for you?",
                 "concern_ref": "Which problem is this about?",
                 "request_ref": R.UNCLEAR_REQUEST,
                 "days_left": "How many days of medicine do you have left?",
                 "medicine": R.MEDICINE_NAME}
        text = texts.get(field, R.WHICH_ONE)
        m.pending_question = {"field": field, "text": text, "person_ref": person}
        return text

    def _reply(self, plan, ref, intent, answers):
        m = self.memory
        decision = plan["decision"]
        if decision == "tool_unavailable":
            self._drop_offer()
            m.finish_request(ref)
            return R.READ_FAILED
        person = m.requests[ref]["person_ref"]
        if decision == "emergency":
            return self._emergency_reply(plan)
        if decision == "ask":
            field = plan["missing_field"]
            day = answers.get("requested_date")
            if field.startswith("requested_date") and day and not self.engine.open_day(day):
                text = R.closed_day(day)
                m.answers.get(ref, {}).pop("requested_date", None)
            else:
                text = plan["question"]
            if field == "new_injury":
                m.injury_asked.add(person)
            m.pending_question = {"field": field, "text": text, "person_ref": person}
            return text
        m.pending_question = None
        if decision == "search_slots":
            slots = plan.get("slots", [])[:3]
            if not slots:
                return R.NO_SLOTS
            m.options_shown = [{"kind": "slot", "slot": s, "intent": intent,
                                "label": f"{R.day_text(s['starts_at'].date())} {R.time_text(s['starts_at'])}"}
                               for s in slots]
            arrival = slots[0]["arrival_minutes"]
            return R.slot_list(slots, arrival, "needs_films" in plan["rules_triggered"])
        if decision == "existing_visit":
            m.finish_request(ref)
            return self._then_next(R.existing_visit(plan["appointment"], self.engine.zone))
        if decision == "transfer":
            # The demo only simulates the transfer. A later correction can still change
            # a nurse triage result, so that request stays open.
            if plan["queue_id"] == "nurse_triage":
                return R.transfer(plan["queue_id"])
            m.finish_request(ref)
            return self._then_next(R.transfer(plan["queue_id"]))
        if decision in ("case", "flag_unknown"):
            m.proposal = {"kind": "case", "intent": intent, "queue": plan["queue_id"],
                          "summary": f"{intent} request to {plan['queue_id']}"}
            if intent == "guardian_delegate":
                return R.GUARDIAN_DELEGATE_OFFER
            return R.case_offer(intent, plan["queue_id"])
        if decision == "cancel":
            m.proposal = {"kind": "cancel", "intent": "cancel", "summary": "cancel appointment"}
            return R.cancel_offer(plan["appointment"], self.engine.zone)
        m.finish_request(ref)
        if decision == "refer_children_hospital":
            return self._then_next(R.UNDER_12)
        if decision == "decline_insurance":
            return self._then_next(R.DECLINE_INSURANCE)
        if decision == "unsupported":
            return R.UNSUPPORTED
        if decision == "answer":
            text = "Yes, that plan is in network." if plan.get("in_network") else "That plan is not in network."
            if plan.get("plan_name"):
                text = R.insurance_summary(plan["plan_name"], plan["in_network"])
            return self._then_next(text)
        if decision == "wait":
            return self._then_next(f"Same-day acute appointments open at {plan['release_time']}.")
        return self._then_next(R.ANYTHING_ELSE)

    def _select(self, number):
        m = self.memory
        if not 1 <= number <= len(m.options_shown):
            if m.proposal:
                self._drop_offer()
                return self._advance()
            return R.CHOOSE_NUMBER
        option = m.options_shown[number - 1]
        if option["kind"] == "appointment":
            m.answers.setdefault(option["person_ref"], {})["appointment_id"] = option["id"]
            m.options_shown = []
            return self._advance()
        # Choosing a number does not book. Repeat the slot and wait for an exact yes.
        slot = option["slot"]
        m.proposal = {"kind": "slot", "intent": option["intent"], "slot": slot, "summary": option["label"]}
        m.pending_question = None
        return R.book_offer(slot)

    def _confirm(self):
        m = self.memory
        proposal = m.proposal
        ref = m.active_request
        try:
            saved = self.clinic.confirm(confirmed=True, reply="yes",
                                        slot_id=proposal["slot"]["id"] if proposal["kind"] == "slot" else None)
        except (psycopg.Error, TimeoutError):
            # A lost connection can leave the outcome unknown. Never repeat a write.
            self._drop_offer()
            m.finish_request(ref)
            return R.SAVE_UNCERTAIN
        except (PermissionError, ValueError):
            saved = None
        m.clear_offer()
        if not saved:
            # Never retry the save automatically. Preview again for current options.
            self.clinic.discard_offer()
            return R.CONFIRM_FAILED + "\n" + self._advance()
        m.finish_request(ref)
        if proposal["kind"] == "slot":
            text = R.booked(proposal["slot"])
        elif proposal["kind"] == "cancel":
            text = R.cancelled()
        elif proposal["intent"] == "guardian_delegate":
            text = R.GUARDIAN_DELEGATE_DONE
        else:
            text = R.case_sent(proposal["queue"])
        return self._then_next(text)

    def _apply_answer(self, value):
        m = self.memory
        question = m.pending_question
        if value == "uncertain" and question["field"] != "new_injury":
            # Keep the answer unknown. A clear answer later can resume this request.
            if question.get("clarified"):
                return "Let's pause this request. Please contact the front desk for help. No change was made."
            question["clarified"] = True
            if question["field"] == "recent_surgery":
                cutoff = self.engine.clock().date() - timedelta(days=self.engine.rules["post_op"]["window_days"])
                question["field"] = "surgery_cutoff"
                question["text"] = f"Have you had surgery on or after {cutoff:%B} {cutoff.day}, {cutoff.year}?"
                return question["text"]
            return "If you're unsure, staff can help. " + question["text"]
        m.pending_question = None
        if question["field"] == "book_concern":
            concern = question["concern_ref"]
            if value is True:
                m.counters["r"] += 1
                ref = f"r{m.counters['r']}"
                person = m.concerns[concern]["person_ref"]
                m.requests = {ref: {"person_ref": person, "intent": "book", "status": "active",
                                    "concern_ref": concern, "provider_words": None, "locations": [],
                                    "preferred_when": None, "appointment_words": None,
                                    "medicine_words": None, "days_left": None,
                                    "deadline_stated": "not_stated", "legal_request": "not_stated"},
                              **m.requests}
                m.request_state[ref] = "open"
                m.quotes[ref] = m.quotes[concern][:1]
                m.active_request = ref
            m.offered_concerns.add(concern)
            return self._advance()
        if question["field"] == "surgery_cutoff":
            question = {**question, "field": "recent_surgery"}
        self._store_answer(question, value)
        return self._advance()

    def _store_answer(self, question, value):
        m = self.memory
        field = question["field"]
        person = question.get("person_ref") or "caller"
        if field == "new_injury" and value == "uncertain":
            value = "still_unsure" if person in m.injury_asked else "uncertain"
        if value == "uncertain" and field != "new_injury":
            return
        if field == "recent_surgery":
            m.answers.setdefault(person, {})[field] = value
        elif m.active_request:
            m.answers.setdefault(m.active_request, {})[field] = value

    def _offer_concern(self):
        """A current problem with no request waits while another request is handled."""
        m = self.memory
        has_request = any(s == "open" for s in m.request_state.values())
        story_only = self.read_tool and m.verified_ref and not has_request and not m.waiting_actions
        if not story_only and (m.verified_ref or not has_request):
            return None
        linked = {item.get("concern_ref") for item in m.requests.values()}
        for ref, concern in m.concerns.items():
            if concern.get("status") == "current" and ref not in linked and ref not in m.offered_concerns:
                if story_only and concern["person_ref"] != m.verified_ref:
                    continue
                part = concern.get("body_part") or "this problem"
                text = (f"Would you like to be seen for your {part}?" if story_only else
                        f"I can help with both. First, would you like to be seen for your {part}?")
                m.pending_question = {"field": "book_concern", "text": text,
                                      "person_ref": concern["person_ref"], "concern_ref": ref}
                return text
        return None

    def _without_request(self):
        m = self.memory
        if m.waiting_actions:
            action = m.waiting_actions[0]
            if m.verified_ref != "caller" or not self.clinic.patient_id:
                m.awaiting_identity = "caller"
                return R.HISTORY_NEEDS_ID if action == "show_history" else R.identity_request()
            m.waiting_actions.pop(0)
            if action == "show_history":
                return R.history(reg.visit_summary(self.clinic))
            if action == "list_appointments" or (action == "lookup" and self.read_tool):
                try:
                    if self.read_tool:
                        result = self._read(action)
                        if result is None:
                            return R.READ_FAILED
                        if action == "lookup":
                            return R.profile_summary(result)
                        visits = result
                    elif self.appointment_tool:
                        self.model_calls += 1
                        visits = self.appointment_tool()
                        if visits is None:
                            return R.FALLBACK
                    else:
                        visits = self.clinic.appointments()
                except PermissionError:
                    m.verified_ref = None
                    m.awaiting_identity = "caller"
                    m.waiting_actions.insert(0, action)
                    return R.identity_request()
                except (psycopg.Error, TimeoutError):
                    return R.READ_FAILED
                return (R.appointment_list(visits, self.engine.zone).replace("Which appointment do you mean?",
                        "Here are your upcoming appointments:") if visits
                        else "I don't see any upcoming appointments on your chart.")
            if action == "register":
                return "You already have a chart with us, so there's no need to register."
            return R.ANYTHING_ELSE
        # No request yet. A current problem after recent surgery still reaches the nurse.
        current = [c for c in m.concerns.values() if c.get("status") == "current"]
        if current and m.verified_ref is None:
            person = current[0]["person_ref"]
            view, evidence = m.view(person)
            adapted = adapt_turn(view, evidence, person_ref=person,
                                 injury_already_asked=person in m.injury_asked,
                                 cutoff_answer=m.answers.get(person, {}).get("recent_surgery"))
            answers = {**adapted.answers, **m.answers.get(person, {})}
            try:
                plan = self.clinic.triage_unverified(None, **answers)
            except PermissionError:
                plan = None
            if plan and plan["decision"] in ("transfer", "emergency"):
                return self._emergency_reply(plan) if plan["decision"] == "emergency" else R.transfer(plan["queue_id"])
            if adapted.ask_for == "recent_surgery":
                return self._ask_for("recent_surgery", None, person, ())
        return R.WHAT_DO_YOU_NEED

    def _identity_prompt(self, ref, person):
        m = self.memory
        relationship = m.people.get(person, {}).get("relationship")
        waiting = [r for r, s in m.request_state.items() if s == "open"]
        others = {m.requests[r]["person_ref"] for r in waiting}
        if relationship in ("child", "other") or (m.people.get(person, {}).get("stated_age") or 99) < 18:
            return R.identity_request("child", several=len(others) > 1)
        if m.verified_ref and m.verified_ref != person:
            return "Now let's take care of your own request. " + R.IDENTITY_FIELDS
        concern = m.concerns.get(m.requests[ref].get("concern_ref") or "", {})
        if m.requests[ref]["intent"] == "book" and concern.get("body_part"):
            return R.booking_intro(concern["body_part"])
        return R.identity_request()

    def _which_one(self, turn):
        m = self.memory
        if m.options_shown:
            lines = [f"{n}. {option['label']}" for n, option in enumerate(m.options_shown, 1)]
            return R.WHICH_ONE + "\n" + "\n".join(lines)
        return R.WHICH_ONE + " " + R.UNCLEAR_REQUEST

    def _other_adult(self, turn):
        """Another adult asking about a child they are not the guardian of."""
        others = {p.ref for p in turn.people if p.relationship == "other"}
        if not others:
            return False
        if any(r.intent == "guardian_delegate" for r in turn.requests):
            return False
        own = [r for r in turn.requests if r.person_ref == "caller"]
        about_other = [r for r in turn.requests if r.person_ref in others]
        return bool(about_other) or (bool(turn.conversation_actions) and not own)

    def _ask_urgent(self, checks):
        person, sign = checks[0]
        self._drop_offer()
        text = R.urgent_check(person, sign)
        self.memory.pending_question = {"field": "urgent_check", "text": text, "person_ref": person,
                                        "sign": sign, "remaining": checks[1:]}
        return text

    def _answer_urgent_check(self, message):
        m = self.memory
        question = m.pending_question
        m.pending_question = None
        # Only a clear no continues. Anything else gets the emergency message.
        if _word(message) not in NO_WORDS:
            return self._emergency(question["person_ref"], question["sign"])
        if question.get("remaining"):
            return self._ask_urgent(question["remaining"])
        parked, m.parked = m.parked, None
        if parked:
            return self._routine(parked[0], "none")
        return self._advance()

    def _crisis(self):
        """Crisis support for thoughts of self-harm. Routine work stops for the session."""
        m = self.memory
        m.emergency = True
        m.emergency_reply = R.SELF_HARM
        self._drop_offer()
        m.pending_question = None
        return R.SELF_HARM

    def _answer_crisis_check(self, message):
        """Only a clear no continues, with the 988 line. Anything else gets crisis support."""
        question = self.memory.pending_question
        self.memory.pending_question = None
        if _word(message) not in NO_WORDS:
            return self._crisis()
        reply = self.handle(question["message"], crisis_cleared=True)
        return reply if reply == R.SELF_HARM else R.SELF_HARM_OK + " " + reply

    def _emergency(self, person, sign):
        m = self.memory
        m.emergency = True
        self._drop_offer()
        m.pending_question = None
        codes = [sign] if sign in self.engine.rules["emergency_flags"] or sign in (
            "hot_swollen_calf", "cold_limb", "blue_limb") else []
        plan = None
        if codes:
            try:
                recent = m.answers.get(person, {}).get("recent_surgery")
                view, evidence = m.view(person)
                surgery = adapt_turn(view, evidence, person_ref=person).answers.get("recent_surgery")
                if self.clinic.patient_id and m.verified_ref == person:
                    plan = self.clinic.preview(None, symptoms=codes, recent_surgery=recent or surgery)
                else:
                    plan = self.clinic.triage_unverified(None, symptoms=codes, recent_surgery=recent or surgery)
            except (PermissionError, ValueError, psycopg.Error, TimeoutError):
                plan = None
        return self._emergency_reply(plan)

    def _emergency_reply(self, plan):
        self.memory.emergency = True
        self._drop_offer()
        if plan and plan.get("queue_id") == "nurse_triage":
            return R.EMERGENCY + "\n" + R.EMERGENCY_POST_OP
        return R.EMERGENCY

    def _drop_offer(self):
        self.clinic.discard_offer()
        self.memory.clear_offer()

    def _then_next(self, text):
        m = self.memory
        if m.next_request() or m.waiting_actions:
            return text + "\n" + self._advance()
        return text + " " + R.ANYTHING_ELSE

    @staticmethod
    def _join(prefix, text):
        return " ".join(prefix + [text]) if prefix else text

    @staticmethod
    def _words(value):
        if isinstance(value, dict):
            return value.get("words", "that")
        return str(value).replace("_", " ")
