"""Phase 3.6 step 1. These tests never need patient records or a database."""
from datetime import timedelta

import pytest

from src.clinic import Clinic
from src.main import main
from src.rule_engine import RuleEngine


@pytest.fixture
def engine():
    return RuleEngine()


# Gap 1. Unknown codes must never hide an emergency, in either order.
@pytest.mark.parametrize("codes", [
    ["unknown_code", " Chest Pain "],
    ["chest_pain", "unknown_code"],
    ["unknown_code", "blue limb"],
])
def test_emergency_beats_unknown(engine, codes):
    plan = engine.evaluate({"intent": "book", "symptoms": codes})
    assert plan["action"] == "emergency_services"
    assert plan["booking_allowed"] is False


def test_unknown_code_blocks_scheduling(engine):
    plan = engine.evaluate(dict(intent="book", age=30, insurance="in_network",
                                body_part="knee", has_imaging=False, symptoms=["unrecognized"],
                                recent_surgery=False, worsening_or_cannot_wait=False))
    assert plan["decision"] == "ask"
    assert plan["missing_field"] == "symptoms"


# Gap 3. Old chart history says nothing about a more recent outside operation.
def test_old_operation_still_asks_about_recent_surgery(engine):
    old = engine.clock().date() - timedelta(days=91)
    facts = dict(intent="book", surgery_dates=[old], symptoms=["pain"])
    assert engine.evaluate(facts)["missing_field"] == "recent_surgery"
    assert engine.evaluate(dict(facts, recent_surgery=False))["missing_field"] == "worsening_or_cannot_wait"
    assert engine.evaluate(dict(facts, recent_surgery=True))["queue_id"] == "nurse_triage"


# Gap 4. A missing cursor would fail immediately if these paths used a chart.
@pytest.mark.parametrize("intent, answers", [
    ("post_op_concern", {}),
    ("book", {"recent_surgery": True, "has_symptoms": True}),
    ("book", {"recent_surgery": True, "new_injury": True}),
])
def test_nurse_triage_without_login(intent, answers):
    clinic = Clinic(None)
    plan = clinic.preview(intent, **answers)
    assert plan["decision"] == "transfer"
    assert plan["queue_id"] == "nurse_triage"
    assert clinic.patient_id is None
    with pytest.raises(PermissionError):
        clinic.confirm(confirmed=True)


def test_routine_request_still_needs_login():
    with pytest.raises(PermissionError):
        Clinic(None).preview("book", body_part="knee")


# Gap 10. The calf symptom always gets the message. Only the queue depends on surgery.
@pytest.mark.parametrize("days", [None, 0, 90, 91, -1])
def test_calf_emergency_window(engine, days):
    dates = [] if days is None else [engine.clock().date() - timedelta(days=days)]
    plan = engine.evaluate(dict(intent="book", symptoms=["hot_swollen_calf"], surgery_dates=dates))
    assert plan["action"] == "emergency_services"
    assert plan["booking_allowed"] is False
    if days is not None and 0 <= days <= 90:
        assert plan["queue_id"] == "nurse_triage"
    else:
        assert "queue_id" not in plan


def test_legacy_calf_label_does_not_prove_surgery():
    plan = Clinic(None).preview("book", symptoms=["hot_swollen_calf_post_op"], recent_surgery=False)
    assert plan["action"] == "emergency_services"
    assert "queue_id" not in plan


@pytest.mark.parametrize("codes, surgery", [
    ("unknown, hot, swollen calf", "no"),
    ("chest pain, unknown", "yes"),
    ("post_op_concern, hot_swollen_calf", "yes"),
])
def test_terminal_message_before_surgery_question(monkeypatch, capsys, codes, surgery):
    prompts = []

    def answer(prompt):
        prompts.append(prompt)
        if "90 days" in prompt:
            assert "emergency services" in capsys.readouterr().out
            return surgery
        assert "Emergency codes" in prompt
        return codes

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr("src.main.db.connect_database", lambda: pytest.fail("Unexpected database access"))
    main()
    assert len(prompts) == 2 and "90 days" in prompts[1]
    assert ("nurse triage" in capsys.readouterr().out) == (surgery == "yes")


def test_terminal_post_op_concern_before_login(monkeypatch, capsys):
    answers = iter(["post_op_concern"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr("src.main.db.connect_database", lambda: pytest.fail("Unexpected database access"))
    main()
    assert "nurse triage" in capsys.readouterr().out


# Unknown words must never delay nurse triage for a postoperative concern.
def test_unrecognized_swelling_after_chart_surgery(engine):
    operation = engine.clock().date() - timedelta(days=10)
    plan = engine.evaluate(dict(intent="book", surgery_dates=[operation], symptoms=["swelling"]))
    assert plan["decision"] == "transfer"
    assert plan["queue_id"] == "nurse_triage"


@pytest.mark.parametrize("intent, answers", [
    ("book", {"recent_surgery": True, "symptoms": ["fever"]}),
    ("post_op_concern", {"symptoms": ["redness"]}),
])
def test_unknown_post_op_symptoms_before_login(intent, answers):
    plan = Clinic(None).preview(intent, **answers)
    assert plan["decision"] == "transfer"
    assert plan["queue_id"] == "nurse_triage"


def test_terminal_unrecognized_swelling_after_surgery(monkeypatch, capsys):
    answers = iter(["post_op_concern, swelling"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr("src.main.db.connect_database", lambda: pytest.fail("Unexpected database access"))
    main()
    assert "nurse triage" in capsys.readouterr().out


def test_emergency_still_precedes_post_op_and_unknown():
    plan = Clinic(None).preview("post_op_concern", symptoms=["redness", "chest pain"],
                                recent_surgery=True)
    assert plan["action"] == "emergency_services"
    assert plan["queue_id"] == "nurse_triage"
