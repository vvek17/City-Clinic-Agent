"""Regression scenarios for interrupted offers, missing dates and offline safety."""
from datetime import date

import pytest

from src import replies as R
from src.adapter import date_range
from src.extraction_schema import When
from src.conversation import Conversation
from tests.test_conversation import (
    MAYA_BROOKS, MAYA_PARK, SEVEN_TABLE, SEVEN_TURNS, Script, clinic, concern,
    no_database, offline, request, scratch_database, sign, snapshot, surgery, turn, when,
)


@pytest.mark.parametrize("words", [
    "My calf is hot and swollen and I want an appointment",
    "I have a hot, swollen calf",
    "my calf is swollen and hot",
    "I have chest pain right now",
    "I have a blue foot",
    "I'm having a stroke",
    "I'm having a heart attack",
])
def test_clear_local_emergency_stops_booking(words, no_database):
    chat, script = offline(fail=True)
    assert chat.handle(words) == R.EMERGENCY
    assert chat.handle("yes") == R.EMERGENCY
    assert not script.calls


@pytest.mark.parametrize("words,code", [
    ("my calf was hot and swollen last month", "hot_swollen_calf"),
    ("my arm is cold", "cold_limb"),
    ("my foot went blue", "blue_limb"),
    ("my fingers are numb", "loss_of_sensation"),
    ("I have partial numbness", "loss_of_sensation"),
    ("I have a fever of 102 with a red incision", "fever_over_101_with_incision"),
    ("possible stroke", "other_danger"),
    ("heart attack", "other_danger"),
    ("I can't feel my hand", "loss_of_sensation"),
])
def test_failed_ai_asks_about_possible_danger(words, code, no_database):
    chat, _ = offline(fail=True)
    assert chat.handle(words) == R.urgent_check("caller", code)
    assert chat.handle("yes") == R.EMERGENCY


def test_denied_calf_does_not_stop_conversation(no_database):
    words = "I don't have a hot swollen calf"
    chat, _ = offline({words: turn(urgent_signs=[sign("hot_swollen_calf", "denied", words)])})
    assert chat.handle(words).endswith(R.WHAT_DO_YOU_NEED)
    assert not chat.memory.emergency


def test_offline_calf_preserves_reported_recent_surgery(no_database):
    chat, _ = offline(fail=True)
    chat.memory.answers["caller"] = {"recent_surgery": True}
    assert chat.handle("my calf is hot and swollen") == R.EMERGENCY + "\n" + R.EMERGENCY_POST_OP


def test_year_inference_only_for_future_appointments():
    today = date(2026, 12, 23)
    january = When(**when("January 12", "calendar_date", month=1, day=12))
    assert date_range(january, today, future=True) == (date(2027, 1, 12),) * 2
    assert date_range(january, today) is None
    assert date_range(When(**when("Dec 23", "calendar_date", month=12, day=23)), today, future=True) == (today,) * 2
    assert date_range(When(**when("Feb 30", "calendar_date", month=2, day=30)), today, future=True) is None


def test_reschedule_yearless_date_reaches_preview(clinic):
    first = "Move my shoulder visit to later in January"
    second = "January 12"
    chat = Conversation(clinic, Script({
        first: turn(requests=[request("new_r1", "reschedule", first, appointment_words="shoulder",
                                      preferred_when=when("later in January", "vague"))]),
        second: turn(requests=[request("r1", "reschedule", second,
                                       preferred_when=when(second, "calendar_date", month=1, day=12))]),
    }))
    assert "Which date" in chat.handle(first)
    assert "Which date" not in chat.handle(second)
    result = chat.submit_identity(MAYA_PARK)
    assert "Which date" not in result
    assert chat._answers("r1", "caller")[1]["requested_date"] == date(2027, 1, 12)


def start_booking(clinic, **extra):
    script = Script({**SEVEN_TABLE, **extra})
    chat = Conversation(clinic, script)
    chat.handle(SEVEN_TURNS[0])
    assert "90 days" in chat.submit_identity(MAYA_BROOKS)
    return chat


@pytest.mark.parametrize("interrupt", ["question", "failure", "urgent", "invalid_option"])
def test_interrupted_slot_cannot_be_confirmed(clinic, interrupt):
    before = snapshot(clinic.cursor)
    words = "When is my next appointment?"
    chat = start_booking(clinic, **{words: turn(conversation_actions=["list_appointments"])})
    chat.handle("no")
    assert "openings" in chat.handle(SEVEN_TURNS[4])
    assert "Type yes" in chat.handle("1")
    if interrupt == "question":
        chat.handle(words)
    elif interrupt == "invalid_option":
        chat.handle("99")
    else:
        chat.extractor.fail = True
        chat.handle("my hand is cold" if interrupt == "urgent" else "something else")
    assert chat.memory.proposal is None
    assert clinic.patient_id
    chat.extractor.fail = True
    chat.handle("yes")
    assert snapshot(clinic.cursor) == before


@pytest.mark.parametrize("field", ["recent_surgery", "worsening_or_cannot_wait"])
def test_two_unsure_answers_pause_without_guessing(clinic, field):
    chat = start_booking(clinic)
    if field == "worsening_or_cannot_wait":
        chat.handle("no")
    assert chat.memory.pending_question["field"] == field
    chat.handle("not sure")
    assert "front desk" in chat.handle("not sure")
    assert field not in chat.memory.answers.get("caller", {})
    assert field not in chat.memory.answers.get("r1", {})
    assert not chat.memory.options_shown and not clinic.appointments()


def test_cutoff_answer_resolves_uncertain_surgery_date(clinic):
    words = "My surgery was about three months ago"
    chat = start_booking(clinic, **{words: turn(surgeries=[
        surgery("new_s1", words, when=when("about three months ago", "ago",
                                          amount=3, unit="month", approximate=True))])})
    assert "on or after" in chat.handle(words)
    assert chat.handle("yes") == R.NURSE_TRIAGE


def test_nope_to_injury_source_means_other(clinic):
    words = "I fell yesterday and hurt my knee. Can I book?"
    chat = Conversation(clinic, Script({words: turn(
        concerns=[concern("new_c1", "I fell yesterday", injury="yes", body_part="knee",
                          injury_when=when("yesterday", "yesterday"))],
        requests=[request("new_r1", "book", "Can I book?", concern_ref="new_c1")])}))
    chat.handle(words)
    assert "related to work" in chat.submit_identity(MAYA_BROOKS)
    assert "related to work" not in chat.handle("nope")
    assert chat.memory.answers["r1"]["injury_source"] == "other"


@pytest.mark.parametrize("intent,kind", [("cancel", "cancel"), ("imaging_result", "case")])
def test_listing_visits_invalidates_other_offers(clinic, intent, kind):
    first = "Cancel my shoulder appointment" if intent == "cancel" else "What were my scan results?"
    other = "When is my next appointment?"
    chat = Conversation(clinic, Script({
        first: turn(requests=[request("new_r1", intent, first, appointment_words="shoulder")]),
        other: turn(conversation_actions=["list_appointments"]),
        "yes": turn(proposal_reply="accept"),
    }))
    before = snapshot(clinic.cursor)
    chat.handle(first)
    chat.submit_identity(MAYA_PARK)
    assert chat.memory.proposal["kind"] == kind
    assert "upcoming appointments" in chat.handle(other)
    assert chat.memory.proposal is None and clinic._pending is None
    chat.handle("yes")
    assert snapshot(clinic.cursor) == before


def test_denial_of_one_sign_does_not_clear_another(no_database):
    text = "No chest pain but my foot is blue"
    chat, _ = offline({text: turn(urgent_signs=[sign("chest_pain", "denied", "No chest pain")])})
    assert chat.handle(text) == R.urgent_check("caller", "blue_limb")


def test_clear_cutoff_no_resumes_symptom_questions(clinic):
    words = "My surgery was around three months ago"
    chat = start_booking(clinic, **{words: turn(surgeries=[
        surgery("new_s1", words, when=when("around three months ago", "ago",
                                          amount=3, unit="month", approximate=True))])})
    assert "on or after" in chat.handle(words)
    assert "getting worse" in chat.handle("no")


def test_verified_emergency_respects_reported_surgery(clinic):
    chat = start_booking(clinic)
    assert chat.handle("yes") == R.NURSE_TRIAGE
    assert chat.handle("my calf is hot and swollen") == R.EMERGENCY + "\n" + R.EMERGENCY_POST_OP


def test_offline_signs_each_need_a_clear_answer(no_database):
    chat, _ = offline(fail=True)
    assert chat.handle("my foot is cold and my arm is blue") == R.urgent_check("caller", "cold_limb")
    assert chat.handle("no") == R.urgent_check("caller", "blue_limb")
    assert chat.handle("yes") == R.EMERGENCY


def test_denial_of_surgery_does_not_cancel_current_calf_emergency(no_database):
    chat, _ = offline(fail=True)
    assert chat.handle("My calf is swollen and hot, no recent surgery") == R.EMERGENCY


def test_failed_extractor_key_error_gets_safety_question(no_database):
    def broken(prompt):
        raise KeyError("missing extraction")

    chat, _ = offline()
    chat.extractor = broken
    assert chat.handle("my arm is cold") == R.urgent_check("caller", "cold_limb")
    assert chat.model_calls == 2


def test_unsure_then_explicit_answer_resumes_safely(clinic):
    chat = start_booking(clinic)
    assert "on or after" in chat.handle("not sure")
    assert "front desk" in chat.handle("still not sure")
    assert chat.handle("yes") == R.NURSE_TRIAGE
