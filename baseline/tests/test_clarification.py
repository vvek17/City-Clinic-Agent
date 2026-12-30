"""Clarification and priority checks for the fictional clinic."""
import pytest

from src.clinic import Clinic
from src.main import main
from src.rule_engine import RuleEngine


@pytest.mark.parametrize("recent, expected", [(None, "recent_surgery"), (False, "symptoms"), (True, "nurse_triage")])
def test_unknown_symptom_before_login(recent, expected):
    facts = dict(intent="book", symptoms=["swelling"], recent_surgery=recent)
    plan = Clinic(None).preview(**facts)
    assert plan == RuleEngine().evaluate(facts)
    assert plan.get("missing_field", plan.get("queue_id")) == expected


@pytest.mark.parametrize("reply, message", [("yes", "nurse triage"), ("no", "symptom code")])
def test_unknown_code_terminal_asks_surgery_first(monkeypatch, capsys, reply, message):
    prompts = []
    answers = iter(["swelling", reply])

    def answer(prompt):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr("src.main.db.connect_database", lambda: pytest.fail("Unexpected chart lookup"))
    main()
    assert "90 days" in prompts[1]
    assert message in capsys.readouterr().out


def book(**answers):
    facts = dict(intent="book", age=35, body_part="knee", insurance="in_network",
                 has_imaging=False, has_symptoms=True, recent_surgery=False,
                 worsening_or_cannot_wait=False)
    return RuleEngine().evaluate({**facts, **answers})


def test_missing_and_uncertain_injury():
    for value in (None, "uncertain"):
        assert book(new_injury=value)["missing_field"] == "new_injury"
    assert book(new_injury=False)["decision"] == "search_slots"
    assert book(new_injury=True)["missing_field"] == "injury_source"
    assert book(new_injury=False, injury_days_ago=1)["missing_field"] == "new_injury"
    assert book(new_injury="uncertain", injury_days_ago=1)["missing_field"] == "new_injury"


def test_no_routine_booking_on_uncertain_fracture():
    plan = book(new_injury="uncertain", body_part="wrist", suspected_problem="fracture")
    assert plan["decision"] == "case" and plan["queue_id"] == "front_desk"
    assert plan["rules_triggered"] == ["suspected_fracture"]
    assert "provider_id" not in plan
    assert "eligible_provider_ids" not in plan


def test_injury_clarification_cannot_hide_urgent_signs():
    assert book(new_injury="uncertain", symptoms=["chest pain"])["decision"] == "emergency"
    assert book(new_injury="uncertain", recent_surgery=True)["queue_id"] == "nurse_triage"
    assert book(new_injury=None, worsening_or_cannot_wait=True)["urgency"] == "urgent"


def test_pain_duration_only_when_it_changes_acute_eligibility():
    facts = dict(new_injury=True, injury_days_ago=1, injury_source="other")
    assert book(**facts, functional_problem=True)["missing_field"] == "pain_days"
    assert book(**facts, functional_problem=False)["slot_type"] == "routine"
    assert book(**facts, functional_problem=True, pain_days=42)["slot_type"] == "acute"
    assert book(**facts, functional_problem=True, pain_days=43)["slot_type"] == "routine"


def test_unknown_fracture_scope_and_minor_rule():
    assert book(body_part="shoulder", problem="fracture", new_injury=False)["decision"] == "flag_unknown"
    plan = book(age=16, guardian_confirmed=True, problem="knee_replacement", new_injury=False)
    assert plan["eligible_provider_ids"] == ["prov_ram"]


@pytest.mark.parametrize("extra,decision,queue", [
    ({"symptoms": ["chest pain"], "recent_surgery": True}, "emergency", "nurse_triage"),
    ({"recent_surgery": True}, "transfer", "nurse_triage"),
    ({"injury_source": "work"}, "transfer", "workers_comp_coordinator"),
    ({"injury_source": "personal_injury"}, "transfer", "personal_injury_intake"),
    ({"injury_source": "car_accident"}, "transfer", "personal_injury_intake"),
    ({"worsening_or_cannot_wait": True}, "case", "provider_staff"),
    ({"new_injury": True, "worsening_or_cannot_wait": True}, "case", "provider_staff"),
    ({"new_injury": True, "injury_source": "other", "worsening_or_cannot_wait": True},
     "case", "provider_staff"),
])
def test_suspected_fracture_yields_to_priority_routes(extra, decision, queue):
    plan = book(body_part="wrist", suspected_problem="fracture", **extra)
    assert (plan["decision"], plan["queue_id"]) == (decision, queue)
    if decision == "emergency":
        assert plan["action"] == "emergency_services"
    if queue == "provider_staff":
        assert plan["urgency"] == "urgent"


def test_likely_replacement_keeps_dev_007_specialist():
    plan = book(body_part="knee", suspected_problem="joint_replacement",
                requested_provider_id="prov_sam", last_visit_date="2022-12-23",
                existing_appointment_id="appt_010", new_injury=False)
    assert plan["eligible_provider_ids"] == ["prov_kim"]
    assert plan["appointment_id"] == "appt_010"
    assert "mention_existing_visit" in plan["rules_triggered"]
    assert "offer_front_desk" in plan["rules_triggered"]


def test_ask_once_then_resume_normal_symptom_flow():
    assert book(new_injury="uncertain")["missing_field"] == "new_injury"
    assert book(new_injury="still_unsure", has_symptoms=None,
                recent_surgery=None, worsening_or_cannot_wait=None)["missing_field"] == "has_symptoms"
    assert book(new_injury="still_unsure", recent_surgery=None,
                worsening_or_cannot_wait=None)["missing_field"] == "recent_surgery"
    assert book(new_injury="still_unsure", worsening_or_cannot_wait=None)["missing_field"] == "worsening_or_cannot_wait"
    assert book(new_injury="still_unsure", recent_surgery=True)["queue_id"] == "nurse_triage"
    assert book(new_injury="still_unsure", worsening_or_cannot_wait=True)["urgency"] == "urgent"
    plan = book(new_injury="still_unsure")
    assert plan["decision"] == "search_slots" and plan["slot_type"] == "routine"
    assert plan["eligible_provider_ids"] == ["prov_sam"]


@pytest.mark.parametrize("part", ["ankle", "foot", "other"])
def test_still_unsure_without_matching_doctor(part):
    plan = book(new_injury="still_unsure", body_part=part)
    assert plan["decision"] == "case" and plan["queue_id"] == "front_desk"
    assert plan["rules_triggered"] == ["uncertain_injury"]
    assert "eligible_provider_ids" not in plan
