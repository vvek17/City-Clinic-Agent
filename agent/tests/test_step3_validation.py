"""Input validation before verification, scheduling or staff case creation."""
import pytest

from src.clinic import Clinic
from src.rule_engine import Request, RuleEngine


@pytest.fixture
def engine():
    return RuleEngine()


ALL_NULL = dict.fromkeys(Request.model_fields)
ASK_INTENT = {
    "decision": "ask", "rules_triggered": ["intent"], "missing_field": "intent",
    "question": "What can I help you with today?",
}


@pytest.mark.parametrize("facts", [
    {}, {"intent": None}, {"intent": "  "}, {"symptoms": None},
    {"body_part": "knee", "insurance": "in_network", "age": 30},
    {"intent": None, "injury_source": "work"}, ALL_NULL,
])
def test_missing_intent_never_starts_an_action(engine, facts):
    assert engine.evaluate(facts) == ASK_INTENT


def test_nulls_keep_their_meaning(engine):
    assert Request.model_validate(ALL_NULL).model_dump() == ALL_NULL
    assert Request().model_dump() == ALL_NULL
    assert engine.check_post_op(None, engine.clock().date()) is None
    assert engine.check_emergency(None)["decision"] == "continue"


@pytest.mark.parametrize("intent", ["unknown", "lookup", "lookup_patient", "identify", "book_flight"])
def test_unsupported_never_proposes_a_case(engine, intent):
    plan = engine.evaluate(dict(intent=intent, has_symptoms=True, worsening_or_cannot_wait=True))
    assert plan["decision"] == "unsupported"
    assert "action" not in plan and "queue_id" not in plan


@pytest.mark.parametrize("changes, expected", [
    ({}, "ask"),
    ({"intent": "lookup_patient"}, "unsupported"),
    ({"intent": "post_op_concern"}, "transfer"),
    ({"recent_surgery": True}, "transfer"),
    ({"intent": "book", "recent_surgery": True}, "transfer"),
    ({"recent_surgery": True, "symptoms": ["unknown_code"]}, "transfer"),
    ({"symptoms": [None, "chest_pain"]}, "emergency"),
    ({"intent": "lookup_patient", "symptoms": ["chest_pain", None]}, "emergency"),
    ({"recent_surgery": True, "symptoms": [None, "hot_swollen_calf"]}, "emergency"),
])
def test_nulls_and_priority_without_database(engine, changes, expected, monkeypatch):
    from src import database

    def forbidden(*args, **kwargs):
        pytest.fail("Unverified request accessed the database")

    for name, value in vars(database).copy().items():
        if callable(value) and getattr(value, "__module__", None) == database.__name__:
            monkeypatch.setattr(database, name, forbidden)
    clinic = Clinic(None)
    facts = {**ALL_NULL, **changes}
    plan = engine.evaluate(facts)
    assert plan["decision"] == expected
    if expected == "transfer" or changes.get("recent_surgery"):
        assert plan["queue_id"] == "nurse_triage"
    if expected == "emergency":
        assert plan["action"] == "emergency_services"
    assert clinic.triage_unverified(**facts) == plan
    assert clinic.preview(**facts) == plan
    with pytest.raises(PermissionError):
        clinic.confirm(confirmed=True)


def test_omitted_intent_at_session_boundary():
    clinic = Clinic(None)
    assert clinic.preview() == ASK_INTENT
    assert clinic.triage_unverified() == ASK_INTENT


def test_null_date_cannot_mask_recent_surgery(engine):
    result = engine.evaluate(dict(ALL_NULL, surgery_dates=[None, "2026-12-20"]))
    assert result["queue_id"] == "nurse_triage"


@pytest.mark.parametrize("intent", ["book", "follow_up"])
def test_unknown_symptoms_are_not_a_denial(engine, intent):
    facts = dict(ALL_NULL, intent=intent, body_part="knee", age=30,
                 has_imaging=False, insurance="in_network")
    assert engine.evaluate(facts)["missing_field"] == "has_symptoms"
    assert engine.evaluate(dict(facts, has_symptoms=False))["decision"] == "search_slots"
    assert engine.evaluate(dict(facts, has_symptoms=True))["missing_field"] == "recent_surgery"


@pytest.mark.parametrize("intent", ["records", "referral", "forms", "records_referral_forms"])
def test_administrative_unknowns(engine, intent):
    facts = dict(ALL_NULL, intent=intent)
    assert engine.evaluate(facts)["missing_field"] == "deadline_stated"
    facts["deadline_stated"] = False
    assert engine.evaluate(facts)["missing_field"] == "is_legal_request"
    facts["is_legal_request"] = False
    plan = engine.evaluate(facts)
    assert plan["urgency"] == "routine" and plan["is_legal_request"] is False
    assert engine.evaluate(dict(facts, deadline_stated=True))["urgency"] == "urgent"


def test_unknown_policy_still_goes_to_staff(engine):
    for policy in [{"insurance": "unlisted_plan"}, {"body_part": "shoulder_fracture"}]:
        facts = dict(intent="book", age=30, body_part="knee", has_symptoms=False, insurance="in_network")
        plan = engine.evaluate({**facts, **policy})
        assert plan["decision"] == "flag_unknown"
        assert plan["action"] == "create_case" and plan["queue_id"] == "front_desk"
