"""One web session = one Conversation, handled one message at a time.

The website only shows what this module returns. The ui value comes from the conversation
memory, never from the reply text. Identity details pass straight through to the shared identity
step and are never logged or returned. The one exception: when no chart matches and the caller
chooses to register, the details stay in server memory until that registration ends, so they
are not sent a second time.
"""
import threading
import time
from collections import OrderedDict
from uuid import uuid4

import psycopg

from src import identity_flow
from src import registration as reg
from src import replies as R
from src.conversation import YES_NO_FIELDS

from .backends import DemoBackend

MAX_SESSIONS = 200
YES_NO_QUESTIONS = YES_NO_FIELDS | {"urgent_check", "crisis_check"}
# Fixed labels for the summary card. The reply text above the card is Python's own wording.
OFFER_TITLES = {"slot": "Book this appointment", "cancel": "Cancel this appointment",
                "case": "Send this request"}
ADDRESS_SUFFIX = ", Larkhaven, ZZ 00000"   # same suffix the terminal form adds


def _items(text):
    # Comma-separated answers, like the terminal form.
    return [item.strip() for item in text.split(",") if item.strip()]


class NotNow(Exception):
    """That registration step is not available right now."""


class Busy(Exception):
    """A message for this session is already being handled."""


class Session:
    def __init__(self, backend):
        self.id = uuid4().hex
        self.lock = threading.Lock()
        self.backend = backend
        self.clinic, self.extractor, read_tool = backend.new_session_parts()
        # Each browser session gets its own conversation and patient memory.
        self.conversation = backend.conversation_class(self.clinic, self.extractor, read_tool=read_tool)
        self.extractor.memory = self.conversation.memory
        self.ended = False
        self.need_guardian = False
        self.used_ai = False
        self.touched = time.monotonic()
        # Registration after a clean no-match: None, "offer", "form" or "review".
        self.registration = None
        self._person = self._guardian = self._form = None

    # ----- what the page should show -------------------------------------------------
    def ui(self):
        m = self.conversation.memory
        if m.emergency:
            return "crisis" if m.emergency_reply == R.SELF_HARM else "emergency"
        if self.ended:
            return "ended"
        if self.registration:
            return "register_" + self.registration
        if m.awaiting_identity:
            return "identity_form"
        if m.proposal:
            return "confirm"
        if m.options_shown:
            return "appointment_options" if m.options_shown[0]["kind"] == "appointment" else "slot_options"
        question = m.pending_question
        if question and question["field"] in YES_NO_QUESTIONS:
            return "yes_no"
        return "text"

    def options(self):
        m = self.conversation.memory
        zone = self.clinic.engine.zone
        visits = {}
        if m.options_shown and m.options_shown[0]["kind"] == "appointment" and self.clinic.patient_id:
            visits = {v["id"]: v for v in self.clinic.appointments()}
        out = []
        for number, option in enumerate(m.options_shown, 1):
            item = {"number": number, "send": str(number), "kind": option["kind"]}
            if option["kind"] == "slot":
                slot = option["slot"]
                start = slot["starts_at"]
                item.update(title=f"{R.day_text(start.date())} at {R.time_text(start)}",
                            detail=f"{R.doctor(slot['provider_id'])}, {R.location(slot['location_id'])}")
            else:
                visit = visits.get(option["id"])
                item["title"] = f"Your {option['label']}"
                if visit:
                    start = visit["starts_at"].astimezone(zone)
                    item["detail"] = (f"{R.day_text(start.date())} at {R.time_text(start)}, "
                                      f"{R.doctor(visit['provider_id'])}, {R.location(visit['location_id'])}")
            out.append(item)
        return out

    def proposal(self):
        offer = self.conversation.memory.proposal
        if not offer:
            return None
        detail = None
        if offer["kind"] == "slot":
            slot = offer["slot"]
            start = slot["starts_at"]
            detail = (f"{R.day_text(start.date())} at {R.time_text(start)} with "
                      f"{R.doctor(slot['provider_id'])} at {R.location(slot['location_id'])}")
        elif offer["kind"] == "case":
            detail = "To " + R.TEAMS.get(offer.get("queue"), "our front desk")
        return {"kind": offer["kind"], "intent": offer.get("intent"),
                "title": OFFER_TITLES.get(offer["kind"], "Confirm"), "detail": detail,
                "confirm_send": "yes", "change_send": "I want a different option"}

    def state(self, reply):
        ui = self.ui()
        form = None
        if ui == "identity_form":
            form = {"guardian": self.need_guardian, "patient_label": identity_flow.PATIENT_FORM,
                    "guardian_label": identity_flow.GUARDIAN_FORM}
        register_form = None
        if ui in ("register_form", "register_review"):
            register_form = {"label": identity_flow.REGISTER_FORM, "guardian": self._guardian is not None,
                             "plans": self.backend.plans(self.clinic)}
        return {"session_id": self.id, "reply": reply, "ui": ui, "options": self.options(),
                "proposal": self.proposal(), "emergency": ui in ("emergency", "crisis"),
                "identity_form": form, "register_form": register_form, "debug": self.debug(ui)}

    def debug(self, ui):
        # Show only node names from the graph, never the raw message or graph state.
        m = self.conversation.memory
        offer = m.proposal
        return {
            "ui": ui,
            **({"last_message_graph_path": self.conversation.graph_path}
               if hasattr(self.conversation, "graph_path") else {}),
            "pending_question": ({"field": m.pending_question["field"], "text": m.pending_question["text"]}
                                 if m.pending_question else None),
            "offer": ({"kind": offer["kind"], "intent": offer.get("intent"), "summary": offer.get("summary")}
                      if offer else None),
            "options_shown": [o["label"] for o in m.options_shown],
            "last_turn_used_ai": self.used_ai,
            ("pretend_ai_extracted" if self.backend.mode == "demo" else "ai_extracted"): self.extractor.last,
            "verified": bool(m.verified_ref),
            "registration_step": self.registration,
            "ai_calls": self.conversation.model_calls,
        }

    # ----- actions --------------------------------------------------------------
    def handle(self, text):
        calls = self.conversation.model_calls
        reply = self.conversation.handle(text)
        self.used_ai = self.conversation.model_calls > calls
        return reply

    def submit_identity(self, person, guardian):
        self.used_ai = False
        result = identity_flow.submit(self.conversation, person, guardian)
        self.need_guardian = result.status == "need_guardian"
        if result.reply == R.NOT_FOUND:
            blocked = identity_flow.registration_block(self.conversation, person, guardian)
            if blocked:
                self.ended = True
                return blocked
            self.registration = "offer"
            self._person, self._guardian = person, guardian
            return identity_flow.REGISTER_OFFER
        if result.ended:
            self.ended = True
        return result.reply

    # ----- new patient registration ---------------------------------------------------
    def _stop_registration(self, reply):
        self.registration = None
        self._person = self._guardian = self._form = None
        self.ended = True
        return reply

    def registration_answer(self, answer):
        """answer is "yes", "no" or "change". Nothing is saved until "yes" on the review step."""
        step = self.registration
        if answer == "no" and step:
            return self._stop_registration(identity_flow.NOTHING_SAVED)
        if (step, answer) in (("offer", "yes"), ("review", "change")):
            self.registration, self._form = "form", None
            return identity_flow.REGISTER_FORM
        if (step, answer) != ("review", "yes"):
            raise NotNow()
        try:
            clinic_id = identity_flow.register(self.conversation, self._form, reply="yes")
        except (PermissionError, ValueError, psycopg.IntegrityError):
            return self._stop_registration(identity_flow.REGISTER_FAILED)
        except psycopg.Error:
            return self._stop_registration(R.SAVE_UNCERTAIN)
        self.registration = None
        self._person = self._guardian = self._form = None
        return " ".join([identity_flow.registered(clinic_id), identity_flow.INSURANCE_PENDING,
                         self.conversation.resume_after_registration()])

    def registration_form(self, fields):
        """Check the new patient form. Raises pydantic ValidationError naming the bad fields."""
        if self.registration != "form":
            raise NotNow()
        self._form = reg.Intake.model_validate({
            "identity": self._person.model_dump(),
            "guardian": self._guardian.model_dump() if self._guardian else None,
            "profile": {
                "phone": self._person.phone,
                "email": fields["email"],
                "address": fields["street"].strip() + ADDRESS_SUFFIX,
                "emergency_contact": {"name": fields["contact_name"],
                                      "relationship": fields["contact_relationship"],
                                      "phone": fields["contact_phone"]},
                "preferred_language": fields["preferred_language"],
                "interpreter_required": fields["interpreter_required"],
                "accessibility_needs": _items(fields["accessibility_needs"]),
                "insurance_plan_id": fields["insurance_plan_id"],
                "insurance_id": fields["insurance_id"].strip(),
            },
            "primary_body_part": fields["primary_body_part"].strip().lower(),
            "allergies": _items(fields["allergies"]),
            "medicines": _items(fields["medicines"]),
            "medical_history": _items(fields["medical_history"]),
        })
        self.registration = "review"
        return identity_flow.REGISTER_REVIEW


class Sessions:
    def __init__(self, store=None, *, backend=None):
        self.backend = backend or DemoBackend(store)
        self.store = self.backend.store          # demo only; None in live mode
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def create(self):
        with self.lock:
            session = Session(self.backend)
            self.items[session.id] = session
            while len(self.items) > MAX_SESSIONS:
                self.items.popitem(last=False)
            return session

    def get(self, session_id):
        with self.lock:
            session = self.items.get(session_id)
            if session:
                session.touched = time.monotonic()
                self.items.move_to_end(session_id)
            return session

    def run(self, session, action):
        """One message at a time per session. A second request while busy is refused."""
        if not session.lock.acquire(blocking=False):
            raise Busy()
        try:
            with self.backend.connected(session.clinic):
                return action()
        finally:
            session.lock.release()
