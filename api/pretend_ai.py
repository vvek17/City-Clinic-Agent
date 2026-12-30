"""Pretend extractor for demo mode. Never calls OpenAI.

It returns the facts a model would extract for the sample messages, plus a few short follow-up
answers those samples lead to. Other messages go through a simple word matcher (body parts,
side, pain words and a few request words), so everyday wording such as "my left shoulder hurts"
works. It is much simpler than a real model. Anything it cannot match raises, so the Conversation
gives its normal fallback reply, exactly as it does when the real model fails.
"""
import re

from src.extraction_schema import TurnExtraction


class NotUnderstood(RuntimeError):
    """The pretend AI has no answer for this message."""


def _turn(**fields):
    base = dict(urgent_signs=[], people=[], concerns=[], surgeries=[], requests=[],
                conversation_actions=[], pending_answer="not_answered", proposal_reply="none",
                selected_option=None, corrections=[], boundary_flags=[], unclear=[])
    return TurnExtraction.model_validate({**base, **fields})


def _concern(ref, quote, **fields):
    base = dict(ref=ref, person_ref="caller", body_part=None, side=None, status="current",
                symptoms=[], started=None, suspected_problem=None, suspected_cause=None,
                injury="not_stated", injury_when=None, injury_source=None, worsening="not_stated",
                limits_function="not_stated", quote=quote)
    return {**base, **fields}


def _request(ref, intent, quote, **fields):
    base = dict(ref=ref, person_ref="caller", intent=intent, status="active", concern_ref=None,
                provider_words=None, locations=[], preferred_when=None, appointment_words=None,
                medicine_words=None, days_left=None, deadline_stated="not_stated",
                legal_request="not_stated", quote=quote)
    return {**base, **fields}


def _sign(name, quote):
    return dict(person_ref="caller", sign=name, status="current", quote=quote)


def _key(text):
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("\u2019", "'")).split())


SAMPLES = {
    "i want to book for my knee": lambda m: _turn(
        concerns=[_concern("new_c1", m, body_part="knee")],
        requests=[_request("new_r1", "book", m, concern_ref="new_c1")]),
    "cancel my appointment": lambda m: _turn(
        requests=[_request("new_r1", "cancel", m)]),
    "i need a refill": lambda m: _turn(requests=[_request("new_r1", "refill", m)]),
    "how much do i owe": lambda m: _turn(requests=[_request("new_r1", "billing_amount", m)]),
    "i have chest pain": lambda m: _turn(urgent_signs=[_sign("chest_pain", m)]),
    "i can't catch my breath": lambda m: _turn(
        urgent_signs=[_sign("shortness_of_breath", m)]),
    "i want to talk to a real person": lambda m: _turn(conversation_actions=["speak_to_staff"]),
}
CHANGE_WORDS = {"change", "something else", "i want a different option", "different option",
                "a different time", "i'd like a different time"}
REJECT_WORDS = {"no", "nope", "no thanks", "don't", "do not"}


# ----- simple word matcher for everyday wording ----------------------------------------
BODY_WORDS = {
    "shoulder": "shoulder", "shoulders": "shoulder", "elbow": "elbow", "elbows": "elbow",
    "forearm": "forearm", "wrist": "wrist", "wrists": "wrist", "hand": "hand", "hands": "hand",
    "finger": "finger", "fingers": "finger", "thumb": "finger", "hip": "hip", "hips": "hip",
    "knee": "knee", "knees": "knee", "foot": "foot", "feet": "foot", "toe": "foot", "toes": "foot",
    "heel": "foot", "ankle": "ankle", "ankles": "ankle", "back": "back", "neck": "neck",
    "spine": "spine",
}
PAIN_WORDS = {"pain", "painful", "hurt", "hurts", "hurting", "ache", "aches", "aching", "sore"}
# Checked in order. The first match wins. Words are whole words in the cleaned message.
INTENT_WORDS = [
    ("cancel", {"cancel", "cancellation"}),
    ("reschedule", {"reschedule", "rebook", "move", "postpone"}),
    ("refill", {"refill", "prescription", "medication", "medicine", "meds"}),
    ("billing_amount", {"owe", "bill", "billing", "balance", "invoice"}),
    ("insurance", {"insurance", "insured", "coverage", "covered"}),
    ("book", {"book", "appointment", "appt", "schedule", "see", "visit", "doctor", "checkup"}),
]
STAFF_PHRASES = ("real person", "human", "receptionist", "front desk", "speak to someone",
                 "talk to someone", "staff")


def _match_words(text):
    """Return a TurnExtraction for everyday wording, or None if nothing is recognized."""
    key = _key(text)
    words = set(key.split())
    quote = text.strip()
    if "chest" in words and words & (PAIN_WORDS | {"tight", "tightness", "pressure"}):
        return _turn(urgent_signs=[_sign("chest_pain", quote)])
    if "breath" in words or "breathe" in words or "breathing" in words:
        return _turn(urgent_signs=[_sign("shortness_of_breath", quote)])
    if any(phrase in key for phrase in STAFF_PHRASES):
        return _turn(conversation_actions=["speak_to_staff"])

    part = next((BODY_WORDS[w] for w in key.split() if w in BODY_WORDS), None)
    if part == "back" and not words & (PAIN_WORDS | {"lower", "upper", "my"}):
        part = None   # "call me back", "come back" are not about the back
    intent = next((name for name, triggers in INTENT_WORDS if words & triggers), None)
    if part and intent in (None, "book"):
        side = next((w for w in ("left", "right") if w in words), None)
        if "both" in words:
            side = "both"
        concern = _concern("new_c1", quote, body_part=part, side=side,
                           symptoms=["pain"] if words & PAIN_WORDS else [])
        return _turn(concerns=[concern], requests=[_request("new_r1", "book", quote, concern_ref="new_c1")])
    if intent:
        return _turn(requests=[_request("new_r1", intent, quote)])
    return None


class PretendExtractor:
    """Called with a Prompt, like the real extractor. Reads the masked text only."""

    def __init__(self):
        self.memory = None          # set by the session, used to answer follow-up questions
        self.last = None            # the last extraction, for the debug panel

    def __call__(self, prompt):
        self.last = None
        result = self._extract(prompt.masked_message)
        self.last = result.model_dump()
        return result

    def _extract(self, text):
        key = _key(text)
        if key in SAMPLES:
            return SAMPLES[key](text.strip())
        m = self.memory
        question = (m.pending_question or {}).get("field") if m else None
        ref = m.active_request if m else None
        intent = m.requests.get(ref, {}).get("intent") if m and ref else None
        if m and m.proposal:
            if key in CHANGE_WORDS:
                return _turn(proposal_reply="change")
            if key in REJECT_WORDS:
                return _turn(proposal_reply="reject")
        if ref and question == "medicine" and re.fullmatch(r"[a-z][a-z \-]{1,40}", key):
            return _turn(requests=[_request(ref, intent, text.strip(), medicine_words=text.strip())])
        if ref and question == "days_left":
            number = re.search(r"\d+", key)
            if number:
                return _turn(requests=[_request(ref, intent, text.strip(), days_left=int(number.group()))])
        # Short answers to an open question are not new requests.
        if not question:
            matched = _match_words(text)
            if matched:
                return matched
        raise NotUnderstood("The pretend AI did not recognize this message.")
