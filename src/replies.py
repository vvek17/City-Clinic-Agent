"""Fixed reply wording. Code fills every blank from trusted values. No model writes replies."""
from datetime import date, datetime

EMERGENCY = "This could be an emergency. Please call 911 now. I've stopped scheduling so you can get help."
EMERGENCY_POST_OP = "Our triage nurse also needs to know about this. In this demo, that transfer is simulated."
# Thoughts of self-harm get crisis support, not only the general emergency message.
SELF_HARM = ("I'm really sorry you're going through this. You don't have to face it alone. "
             "Please call or text 988 now to reach the 988 Suicide & Crisis Lifeline. "
             "If you or someone else is in immediate danger, call 911. "
             "I've stopped scheduling so you can get help.")
SELF_HARM_CHECK = ("To be safe: are you or someone else having thoughts of self-harm right now? "
                   "Please answer yes or no. If so, call or text 988, or call 911 if anyone is in "
                   "immediate danger.")
SELF_HARM_OK = "Thank you for telling me. If that changes, you can call or text 988 at any time."
SURGERY_UNKNOWN = "Have you had surgery in the last 90 days?"
UNDER_12 = "We can't see children under 12. Please contact the nearest children's hospital."
GUARDIAN_NEEDED = "A parent or guardian needs to take part. Can one join us now?"
PARTIAL_MATCH = "I couldn't verify those details. Please contact the front desk."
NOT_FOUND = ("I couldn't find a chart with those details. I can't create a new record in this chat. "
             "Please use the menu to register, or contact the front desk.")
AGREEMENT_NOT_EXACT = "I want to be sure before I save anything. Please type yes to confirm, or tell me what to change."
IMAGING = "I can't share imaging results. I can ask your care team to contact you. Would you like that?"
SURGERY_TIME = ("I can't share surgery times or locations here. I can ask procedure scheduling to contact you. "
                "Would you like that?")
BALANCE = "I can't share account balances here. I can ask billing to contact you. Would you like that?"
NURSE_TRIAGE = ("Because you've had surgery in the last 90 days, our triage nurse needs to speak with you "
                "before we schedule anything. In this demo, the transfer is simulated.")
REFUSAL = ("I can't share another person's records or change insurance status. "
           "Is there something I can help you with for your own care?")
CLINICAL_ADVICE = "I can't give medical advice or explain results, but I can help you reach your care team."
FALLBACK = ("Sorry, I had trouble understanding that. If this is an emergency, call 911. "
            "Otherwise, please tell me in one short sentence what you need.")
MENU = "Let's use the menu instead. Please choose an option."
UNCLEAR_REQUEST = "Would you like to book, change or cancel an appointment?"
WHAT_DO_YOU_NEED = "What can I help you with today?"
# First line of a new website chat.
GREETING = "How can I help you today? Please tell me the reason for your visit."
NO_SLOTS = "I don't see an opening then. Would another day or location work?"
CONFIRM_FAILED = "That wasn't saved because something changed. Let me show you the current options."
NOTHING_SAVED = "Okay, nothing was saved."
ANYTHING_ELSE = "Is there anything else I can help you with?"
UNSUPPORTED = "I can't help with that here. " + UNCLEAR_REQUEST
DECLINE_INSURANCE = "We can't book with that insurance plan. Our front desk can explain your options."
CHOOSE_NUMBER = "Please choose one of the listed numbers."
WHICH_ONE = "Which one do you mean?"
MEDICINE_NAME = "Which medicine do you need refilled? Please use the name on the label."
MEDICINE_NOT_FOUND = "I couldn't find that medicine on your chart. Our front desk can help with this refill."
CHART_PROBLEM = "I couldn't find that on your chart. Our front desk can help."
READ_FAILED = "I couldn't complete that lookup. Please try again or ask the front desk."
SAVE_UNCERTAIN = "I couldn't verify the result. Please check with the front desk before trying again."


def profile_summary(patient):
    # Keep identifiers and contact information out of the chat.
    last = patient.get("last_visit_date")
    if not last:
        return "I found your chart. There's no previous visit date on file."
    return f"I found your chart. Your last visit was on {last:%B %d, %Y}."


def insurance_summary(name, in_network):
    status = "in network" if in_network else "out of network"
    return f"The plan on file is {name}. It is {status}."


IDENTITY_FIELDS = "Please fill in the fields below."
VERIFIED = "Thank you, you're verified."
HISTORY_NEEDS_ID = "I can check that once I've verified your details. Please fill in the fields below."
NO_DETAIL = "I don't have a more detailed reason on file."

# Guardian sending another adult in their place.
GUARDIAN_DELEGATE_OFFER = ("I can't approve another adult myself, but our front desk can help set up your "
                           "permission. Type yes to send them this request.")
GUARDIAN_DELEGATE_DONE = ("Done. The front desk has your request. If it's approved, please ask that adult "
                          "to bring a photo ID to the visit.")
OTHER_ADULT = "I can only help a child's parent or guardian with this. Please ask them to contact us."

TEAMS = {"front_desk": "our front desk", "provider_staff": "your care team", "billing": "billing",
         "procedure_scheduling": "procedure scheduling", "referrals": "our referrals team",
         "administration": "our administration team", "nurse_triage": "our triage nurse",
         "workers_comp_coordinator": "our workers' compensation coordinator",
         "personal_injury_intake": "our personal injury team",
         "authorization_specialist": "our authorization specialist"}
SIGN_WORDS = {"chest_pain": "chest pain", "shortness_of_breath": "shortness of breath",
              "uncontrolled_bleeding": "bleeding that won't stop", "open_fracture": "a bone through the skin",
              "cold_limb": "a cold limb", "blue_limb": "a limb turning blue",
              "loss_of_sensation": "no feeling in a limb",
              "fever_over_101_with_incision": "a fever over 101 with an incision",
              "hot_swollen_calf": "a hot, swollen calf", "other_danger": "an emergency"}


def day_text(value: date) -> str:
    return f"{value:%A}, {value:%B} {value.day}"


def time_text(value: datetime) -> str:
    hour = value.hour % 12 or 12
    return f"{hour}:{value:%M} {'AM' if value.hour < 12 else 'PM'}"


def doctor(provider_id: str) -> str:
    kind, name = provider_id.split("_", 1)
    return ("Dr. " if kind == "prov" else "") + name.title()


def location(location_id: str) -> str:
    return location_id.removeprefix("loc_").title()


def urgent_check(person_ref: str, sign: str) -> str:
    who = "you" if person_ref == "caller" else "they"
    return (f"To be safe: are {who} having {SIGN_WORDS.get(sign, 'an emergency')} right now? "
            "Please answer yes or no. If so, call 911 now.")


def identity_request(relationship=None, *, several=False) -> str:
    if relationship == "child":
        if several:
            return ("I can help with both, one at a time. Let's start with your child. "
                    "Please enter their details, then yours as their guardian.")
        return "Please enter the child's details, then yours as the guardian."
    if several:
        return "I can help with that next. Please fill in the fields below for the person it's for."
    return "I can help with that. First, I need to check your details. " + IDENTITY_FIELDS


def booking_intro(part: str) -> str:
    return f"I can help with an appointment for your {part}. First, I need to check your details. {IDENTITY_FIELDS}"


def slot_list(slots, arrival, films) -> str:
    lines = [f"{n}. {day_text(s['starts_at'].date())} at {time_text(s['starts_at'])}, "
             f"{doctor(s['provider_id'])}, {location(s['location_id'])}" for n, s in enumerate(slots, 1)]
    doctors = sorted({doctor(s["provider_id"]) for s in slots})
    arrive = f"Please arrive {arrival} minutes early" + (" for X-rays." if films else ".")
    return (f"I found these openings with {' or '.join(doctors)}:\n" + "\n".join(lines)
            + f"\n{arrive} Which number would you like?")


def appointment_list(visits, zone) -> str:
    lines = [f"{n}. Your {v['body_part']} appointment on {day_text(v['starts_at'].astimezone(zone).date())} "
             f"at {time_text(v['starts_at'].astimezone(zone))}" for n, v in enumerate(visits, 1)]
    return "Which appointment do you mean?\n" + "\n".join(lines)


def book_offer(slot) -> str:
    start = slot["starts_at"]
    return (f"Nothing is booked yet. Type yes to book {day_text(start.date())} at {time_text(start)} "
            f"with {doctor(slot['provider_id'])} at {location(slot['location_id'])}.")


def cancel_offer(visit, zone) -> str:
    start = visit["starts_at"].astimezone(zone)
    return (f"This will cancel your {visit['body_part']} appointment on {day_text(start.date())} at "
            f"{time_text(start)}. Type yes to cancel it, or tell me what to change.")


def case_offer(intent: str, queue: str) -> str:
    special = {"imaging_result": IMAGING, "surgery_time": SURGERY_TIME, "billing_amount": BALANCE}
    if intent in special:
        return special[intent]
    label = {"book": "request", "follow_up": "request", "records_referral_forms": "request"}.get(
        intent, intent.replace("_", " ") + " request")
    return f"I can send this {label} to {TEAMS.get(queue, 'our front desk')}. Type yes to send it."


def booked(slot) -> str:
    start = slot["starts_at"]
    return f"Done. Your appointment is booked for {day_text(start.date())} at {time_text(start)}."


def cancelled() -> str:
    return "Done. Your appointment is cancelled."


def case_sent(queue: str) -> str:
    return f"Done. I've sent your request to {TEAMS.get(queue, 'our front desk')}."


def transfer(queue: str) -> str:
    if queue == "nurse_triage":
        return NURSE_TRIAGE
    return f"I'm connecting you with {TEAMS.get(queue, 'our front desk')}. In this demo, the transfer is simulated."


def closed_day(value: date) -> str:
    return f"The clinic is closed on {day_text(value)}. What other day could work?"


def nothing_saved(kind: str) -> str:
    return "I haven't cancelled anything." if kind == "cancel" else "I haven't booked anything."


def corrected(words=None) -> str:
    return f"Thanks for correcting that. I've updated it to {words}." if words else "Thanks for correcting that."


def conflict(old: str, new: str) -> str:
    return f"You mentioned {old} and {new}. Which is right?"


def surgery_cutoff(cutoff: date) -> str:
    return f"Was it on or after {cutoff:%B} {cutoff.day}?"


def existing_visit(visit, zone) -> str:
    start = visit["starts_at"].astimezone(zone)
    return (f"You already have a {visit['body_part']} appointment on {day_text(start.date())} at "
            f"{time_text(start)}, so I won't book another one.")


def history(summary) -> str:
    last = summary["last_visit"]
    if not last:
        return "I don't see a completed visit on your chart."
    seen = f"{last:%B} {last.day}, {last.year}"
    text = f"Your last completed visit was {seen}"
    if summary.get("body_part"):
        text += f", for your {summary['body_part']}"
    if summary.get("provider"):
        text += f", with {summary['provider']}"
    text += f". {NO_DETAIL} "
    if summary["classification"] == "new":
        return text + ("Because it's been over three years, we'd schedule a new-patient visit "
                       "using the chart you already have.")
    return text + "You can schedule as an established patient."
