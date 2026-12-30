"""Convert one caller's selected request into facts. Never call preview or confirm here."""
from dataclasses import dataclass
from datetime import date, timedelta
import re
from typing import Optional

from .extraction_schema import TurnExtraction, When
from .rule_engine import RuleEngine, months_before


ALLOWED = {
    "body_part", "suspected_problem", "symptoms", "has_symptoms", "worsening_or_cannot_wait",
    "recent_surgery", "injury_source", "new_injury", "injury_days_ago", "functional_problem",
    "pain_days", "requested_date", "location_ids", "requested_provider_id", "deadline_stated",
    "is_legal_request", "days_left", "medicine", "appointment_id",
}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class AdaptedTurn:
    """An ask_for value blocks preview. It names a field, not a caller reply."""
    intent: Optional[str]
    answers: dict
    ask_for: Optional[str] = None
    urgent_checks: tuple = ()  # (person_ref, sign) pairs, including failed quotes.

    def __post_init__(self):
        if not self.answers.keys() <= ALLOWED:
            raise ValueError("Unexpected preview field")


def validate_quotes(turn: TurnExtraction, masked_message: str):
    """Remove ungrounded items, preserving a safety check for every failed urgent quote."""
    cleaned = {}
    urgent_checks = []
    for field in ("urgent_signs", "concerns", "surgeries", "requests", "corrections", "unclear"):
        items = []
        for item in getattr(turn, field):
            if item.quote.strip() and item.quote in masked_message:
                items.append(item)
            elif field == "urgent_signs":
                urgent_checks.append((item.person_ref, item.sign))
        cleaned[field] = items
    return turn.model_copy(update=cleaned), urgent_checks


def date_range(when: Optional[When], today: date, *, future=False):
    """Inclusive bounds. Never choose a specific day from an imprecise range."""
    if not when or when.kind == "vague":
        return None
    spread = 0
    try:
        if when.kind in ("today", "tomorrow", "yesterday"):
            center = today + timedelta(days={"today": 0, "tomorrow": 1, "yesterday": -1}[when.kind])
        elif when.kind == "calendar_date":
            if None in (when.month, when.day):
                return None
            year = when.year
            if year is None:
                # Only appointment preferences imply the next occurrence.
                # A yearless surgery date must never decide the 90-day cutoff.
                if not future:
                    return None
                year = today.year
                if (when.month, when.day) < (today.month, today.day):
                    year += 1
            center = date(year, when.month, when.day)
        elif when.kind == "weekday":
            if not when.weekday:
                return None
            offset = WEEKDAYS.index(when.weekday) - today.weekday()
            center = today + timedelta(days=offset % 7 if future else -((-offset) % 7))
        else:
            if when.amount is None or when.amount < 0 or not when.unit:
                return None
            count = when.amount if when.kind == "ago" else -when.amount
            if when.unit in ("month", "year"):
                center = months_before(today, count * (12 if when.unit == "year" else 1))
                spread = 15 if when.unit == "month" else 183
            else:
                center = today - timedelta(days=count * (7 if when.unit == "week" else 1))
                spread = 3 if when.unit == "week" else 0
        delta = timedelta(days=max(spread, int(when.approximate)))
        return center - delta, center + delta
    except (ValueError, OverflowError):
        return None


def _surgery_status(surgeries, today, window):
    cutoff = today - timedelta(days=window)
    outside = False
    unclear = False
    for surgery in surgeries:
        if surgery.status == "planned":
            continue
        if surgery.status == "denied_recent":
            outside = True
            continue
        bounds = date_range(surgery.when, today)
        if surgery.status == "uncertain" or not bounds or bounds[0] > today:
            unclear = True
        elif bounds[0] >= cutoff:
            return True, False
        elif bounds[1] < cutoff:
            outside = True
        else:
            unclear = True
    if unclear:
        return None, True
    return (False if outside else None), False


def _put_answer(answers, key, value):
    # Only explicit yes and no become booleans.
    if value in ("yes", "no"):
        answers[key] = value == "yes"


def _concern_answers(concern, today, injury_already_asked):
    facts = {}
    if concern.status not in ("current", "denied"):
        return facts
    if concern.body_part:
        facts["body_part"] = concern.body_part
    if concern.status == "denied":
        facts["has_symptoms"] = False
        return facts
    facts["has_symptoms"] = True
    codes = [code for code in concern.symptoms if code not in ("pain", "other")]
    if codes:
        facts["symptoms"] = codes
    if concern.suspected_problem:
        facts["suspected_problem"] = concern.suspected_problem
    _put_answer(facts, "worsening_or_cannot_wait", concern.worsening)
    _put_answer(facts, "functional_problem", concern.limits_function)
    _put_answer(facts, "new_injury", concern.injury)
    if concern.injury == "uncertain":
        facts["new_injury"] = "still_unsure" if injury_already_asked else "uncertain"
    if concern.injury_source:
        facts["injury_source"] = concern.injury_source
    for key, when in (("injury_days_ago", concern.injury_when), ("pain_days", concern.started)):
        bounds = date_range(when, today)
        if bounds and bounds[0] == bounds[1] and bounds[0] <= today:
            facts[key] = (today - bounds[0]).days
    return facts


def _match_appointment(words, appointments, zone):
    # Only match against upcoming visits supplied by the verified session.
    # Never treat an ID in caller text as proof of ownership.
    if not words:
        return None
    # A body part alone cannot identify the right day if the caller also named one.
    weekdays = re.findall(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", words.lower())
    dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", words)
    parts = re.findall(r"\b(?:shoulder|elbow|forearm|wrist|hand|finger|hip|knee|foot|ankle|back|neck|spine)\b",
                       words.lower())
    if not (weekdays or dates or parts):
        return None
    matches = []
    for visit in appointments:
        day = visit["starts_at"].astimezone(zone).date()
        if (all(w == day.strftime("%A").lower() for w in weekdays)
                and all(d == day.isoformat() for d in dates)
                and all(p == visit["body_part"] for p in parts)):
            matches.append(visit["id"])
    return matches[0] if len(matches) == 1 else None


def adapt_turn(turn: TurnExtraction, masked_message: str, *, person_ref: str,
               request_ref=None, appointments=(), injury_already_asked=False,
               cutoff_answer: Optional[bool] = None) -> AdaptedTurn:
    """Select one person and request. Supply only that verified person's upcoming visits."""
    engine = RuleEngine()
    today = engine.clock().date()
    clean, checks = validate_quotes(turn, masked_message)
    facts = {}
    surgeries = [s for s in clean.surgeries if s.person_ref == person_ref]
    recent, check_date = _surgery_status(surgeries, today, engine.rules["post_op"]["window_days"])
    if recent is not None:
        facts["recent_surgery"] = recent

    # Do not let another request, a failed quote or an ambiguous date hide an emergency.
    current = []
    for sign in clean.urgent_signs:
        if sign.status in ("denied", "past"):
            continue
        if sign.status == "uncertain" or sign.sign == "other_danger" or sign.person_ref != person_ref:
            checks.append((sign.person_ref, sign.sign))
        else:
            current.append(sign.sign)
    if current:
        facts["symptoms"] = current
        return AdaptedTurn(None, facts, urgent_checks=tuple(checks))
    if checks:
        return AdaptedTurn(None, facts, "urgent_sign", tuple(checks))
    if check_date and cutoff_answer is None:
        return AdaptedTurn(None, facts, "recent_surgery")
    if check_date:
        facts["recent_surgery"] = cutoff_answer

    requests = [r for r in clean.requests if r.person_ref == person_ref and r.status == "active"
                and (request_ref is None or r.ref == request_ref)]
    if len(requests) > 1:
        return AdaptedTurn(None, facts, "request_ref")
    if not requests:
        if request_ref is not None:
            return AdaptedTurn(None, facts, "request_ref")
        # A correction or answer can supply facts without requesting an action.
        concerns = [c for c in clean.concerns if c.person_ref == person_ref
                    and c.status in ("current", "denied")]
        if len(concerns) == 1:
            facts.update(_concern_answers(concerns[0], today, injury_already_asked))
        elif len(concerns) > 1:
            return AdaptedTurn(None, facts, "concern_ref")
        return AdaptedTurn(None, facts)
    request = requests[0]
    if request.concern_ref:
        matches = [c for c in clean.concerns if c.ref == request.concern_ref and c.person_ref == person_ref]
        if len(matches) != 1 or matches[0].status in ("uncertain", "resolved"):
            return AdaptedTurn(None, facts, "concern_ref")
        facts.update(_concern_answers(matches[0], today, injury_already_asked))

    _put_answer(facts, "deadline_stated", request.deadline_stated)
    _put_answer(facts, "is_legal_request", request.legal_request)
    if request.days_left is not None:
        if request.days_left < 0:
            return AdaptedTurn(None, facts, "days_left")
        facts["days_left"] = request.days_left
    if request.medicine_words:
        facts["medicine"] = request.medicine_words
    if request.locations:
        facts["location_ids"] = ["loc_" + location for location in request.locations]
    if request.provider_words:
        name = re.sub(r"^dr\.?\s+", "", request.provider_words.strip(), flags=re.I).lower()
        provider = "prov_" + name
        if provider not in engine.providers:
            return AdaptedTurn(None, facts, "requested_provider_id")
        facts["requested_provider_id"] = provider
    if request.preferred_when:
        bounds = date_range(request.preferred_when, today, future=True)
        if not bounds or bounds[0] != bounds[1]:
            return AdaptedTurn(None, facts, "requested_date")
        facts["requested_date"] = bounds[0]
    if request.intent in ("cancel", "reschedule"):
        visit_id = _match_appointment(request.appointment_words, appointments, engine.zone)
        if not visit_id:
            return AdaptedTurn(None, facts, "appointment_id")
        facts["appointment_id"] = visit_id
    return AdaptedTurn(request.intent, facts)
