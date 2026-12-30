"""Age and guardian steps for local identity forms. Shared by the terminal and the website.

Names, birth dates and phone numbers arrive here from local form fields only. They are never
sent to the model and never stored in the conversation memory.
"""
from dataclasses import dataclass
from typing import Callable, Optional

from . import registration
from . import replies as R

PATIENT_FORM = "Patient details (local only)"
GUARDIAN_FORM = "Linked guardian details (local only)"
# After these replies the session stops. The caller must contact the front desk.
ENDS_SESSION = (R.NOT_FOUND, R.PARTIAL_MATCH, R.GUARDIAN_NEEDED, R.UNDER_12)


def age_step(clinic, person) -> str:
    """Return "adult", "minor" (a linked guardian must also be entered) or "under_12"."""
    decision = registration.age_policy(clinic, person)["decision"]
    return decision if decision in ("adult", "minor") else "under_12"


@dataclass(frozen=True)
class IdentityResult:
    reply: Optional[str]     # fixed reply text, or None when only the guardian form is needed
    status: str              # "continue", "need_guardian" or "ended"

    @property
    def ended(self):
        return self.status == "ended"


def submit(conversation, person, guardian=None, *, connect: Optional[Callable[[], None]] = None):
    """Run the age check, ask for a guardian when needed, then verify the patient."""
    age = age_step(conversation.clinic, person)
    if age == "under_12":
        return IdentityResult(R.UNDER_12, "ended")
    if age == "minor" and guardian is None:
        return IdentityResult(None, "need_guardian")
    if age == "adult":
        guardian = None   # adults verify with their own details only
    if connect:
        connect()
    reply = conversation.submit_identity(person, guardian)
    return IdentityResult(reply, "ended" if reply in ENDS_SESSION else "continue")


# ----- new patient registration after a clean no-match ---------------------------------
REGISTER_OFFER = "I couldn't find a matching chart. Check your details before registering."
REGISTER_FORM = "New patient form (local only). Use fictional details."
REGISTER_REVIEW = "Review your registration (local only)"
NOTHING_SAVED = "Nothing saved."
REGISTER_FAILED = "I couldn't complete registration. Please contact the front desk."
INSURANCE_PENDING = "Insurance eligibility is pending staff review."


def registered(clinic_id) -> str:
    return f"Registration saved. Your clinic ID is {clinic_id}."


def registration_block(conversation, person, guardian=None) -> Optional[str]:
    """None if this caller may start a new registration, else the reply that ends the chat.

    Only a clean no-match qualifies. A partial match always goes to staff, and a child can
    only be registered with a linked adult who is already a verified patient.
    """
    m = conversation.memory
    target = m.awaiting_identity
    relationship = m.people.get(target, {}).get("relationship")
    if target != "caller" and (relationship != "child" or guardian is None):
        return R.PARTIAL_MATCH
    if age_step(conversation.clinic, person) == "minor":
        try:
            registration.guardian_details(conversation.clinic, person, guardian)
        except (PermissionError, ValueError):
            return R.GUARDIAN_NEEDED
    return None


def register(conversation, form, *, reply) -> str:
    """Save one confirmed registration and return the new clinic ID.

    The caller then resumes the original request with conversation.resume_after_registration().
    Raises PermissionError or ValueError when the clinic refuses the registration.
    """
    clinic = conversation.clinic
    if reply != "yes" or clinic.patient_id:
        raise PermissionError("Registration requires a new patient and explicit confirmation.")
    if hasattr(clinic, "register_patient"):
        clinic_id = clinic.register_patient(form, reply=reply)
    else:
        clinic_id = registration.register(clinic, form, confirmed=True)
    return clinic_id
