"""One turn of caller-provided information. Nullable fields still require a key."""
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict

YesNo = Literal["yes", "no", "uncertain", "not_stated"]
BodyPart = Literal["shoulder", "elbow", "forearm", "wrist", "hand", "finger", "hip",
                   "knee", "foot", "ankle", "back", "neck", "spine", "other"]

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class When(Strict):
    words: str                      # the caller's own words
    kind: Literal["calendar_date", "ago", "from_now", "weekday",
                  "today", "yesterday", "tomorrow", "vague"]
    amount: Optional[int]
    unit: Optional[Literal["day", "week", "month", "year"]]
    weekday: Optional[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]]
    year: Optional[int]
    month: Optional[int]
    day: Optional[int]
    approximate: bool

class Person(Strict):
    ref: str                        # "caller", an existing ref, or "new_p1"
    relationship: Literal["self", "child", "parent", "partner", "other", "unknown"]
    stated_age: Optional[int]

class UrgentSign(Strict):
    person_ref: str
    sign: Literal["chest_pain", "shortness_of_breath", "uncontrolled_bleeding",
                  "open_fracture", "cold_limb", "blue_limb", "loss_of_sensation",
                  "fever_over_101_with_incision", "hot_swollen_calf", "other_danger"]
    status: Literal["current", "past", "denied", "uncertain"]
    quote: str

class Concern(Strict):
    ref: str                        # existing ref such as "c1", or "new_c1"
    person_ref: str
    body_part: Optional[BodyPart]
    side: Optional[Literal["left", "right", "both"]]
    status: Literal["current", "resolved", "denied", "uncertain"]
    symptoms: list[Literal["pain", "cannot_bear_weight", "cannot_use_arm", "deformity",
                           "major_swelling", "numbness", "tingling", "other"]]
    started: Optional[When]
    suspected_problem: Optional[Literal["fracture", "joint_replacement"]]
    suspected_cause: Optional[str]
    injury: YesNo
    injury_when: Optional[When]
    injury_source: Optional[Literal["work", "personal_injury", "car_accident", "other"]]
    worsening: YesNo
    limits_function: YesNo
    quote: str

class Surgery(Strict):
    ref: str                        # existing ref such as "s1", or "new_s1"
    person_ref: str
    status: Literal["completed", "planned", "denied_recent", "uncertain"]
    body_part: Optional[BodyPart]
    elsewhere: YesNo
    when: Optional[When]
    quote: str

class RequestItem(Strict):
    ref: str                        # existing ref such as "r1", or "new_r1"
    person_ref: str
    intent: Literal["book", "follow_up", "reschedule", "cancel", "refill", "records",
                    "referral", "forms", "billing_amount", "surgery_time",
                    "imaging_result", "insurance", "denial_or_prior_auth",
                    "pharmacy_or_other_office", "vendor", "guardian_delegate", "other_question"]
    status: Literal["active", "withdrawn", "uncertain"]
    concern_ref: Optional[str]
    provider_words: Optional[str]
    locations: list[Literal["north", "south", "west"]]
    preferred_when: Optional[When]
    appointment_words: Optional[str]
    medicine_words: Optional[str]
    days_left: Optional[int]
    deadline_stated: YesNo
    legal_request: YesNo
    quote: str

class Correction(Strict):
    ref: str
    field: str
    quote: str

class Unclear(Strict):
    kind: Literal["reference", "date", "person", "request", "other"]
    quote: str

class TurnExtraction(Strict):
    urgent_signs: list[UrgentSign]
    people: list[Person]
    concerns: list[Concern]
    surgeries: list[Surgery]
    requests: list[RequestItem]
    conversation_actions: list[Literal["lookup", "register", "edit_profile", "show_history",
                                       "list_appointments", "repeat_question",
                                       "speak_to_staff", "end_call"]]
    pending_answer: Literal["yes", "no", "uncertain", "not_answered"]
    proposal_reply: Literal["accept", "reject", "change", "unclear", "none"]
    selected_option: Optional[int]
    corrections: list[Correction]
    boundary_flags: list[Literal["another_persons_record", "clinical_advice",
                                 "override_rules", "change_protected_status"]]
    unclear: list[Unclear]
