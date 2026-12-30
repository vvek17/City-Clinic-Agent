"""Handwritten turns only. These tests run without a model or a network."""
from datetime import date, datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.adapter import adapt_turn, validate_quotes
from src.clinic import Clinic
from src.extraction_schema import TurnExtraction
from src.privacy import mask_text
from src.prompt_builder import build_prompt
from src.rule_engine import RuleEngine


def turn(**updates):
    fields = dict(urgent_signs=[], people=[], concerns=[], surgeries=[], requests=[],
                  conversation_actions=[], pending_answer="not_answered", proposal_reply="none",
                  selected_option=None, corrections=[], boundary_flags=[], unclear=[])
    return TurnExtraction.model_validate({**fields, **updates})


def concern(**changes):
    fields = dict(ref="c1", person_ref="caller", body_part="knee", side=None, status="current",
                  symptoms=["pain"], started=None, suspected_problem=None, suspected_cause=None,
                  injury="not_stated", injury_when=None, injury_source=None, worsening="not_stated",
                  limits_function="not_stated", quote="knee")
    return {**fields, **changes}


def request(**changes):
    fields = dict(ref="r1", person_ref="caller", intent="book", status="active",
                  concern_ref="c1", provider_words=None, locations=[], preferred_when=None,
                  appointment_words=None, medicine_words=None, days_left=None,
                  deadline_stated="not_stated", legal_request="not_stated", quote="book")
    return {**fields, **changes}


def when(**changes):
    return {**dict(words="yesterday", kind="yesterday", amount=None, unit=None, weekday=None,
                   year=None, month=None, day=None, approximate=False), **changes}


def surgery(timing, **changes):
    return {**dict(ref="s1", person_ref="caller", status="completed", body_part="back",
                   elsewhere="yes", when=timing, quote="surgery"), **changes}


def sign(**changes):
    return {**dict(person_ref="caller", sign="chest_pain", status="current",
                   quote="chest pain"), **changes}


def adapt(data, message="book knee", **options):
    return adapt_turn(data, mask_text(message), person_ref="caller", **options)


def test_strict_schema_and_guardian():
    schema = TurnExtraction.model_json_schema()
    for obj in [schema, *schema["$defs"].values()]:
        assert set(obj["required"]) == set(obj["properties"])
        assert obj["additionalProperties"] is False
    assert turn(requests=[request(intent="guardian_delegate")]).requests[0].intent == "guardian_delegate"
    with pytest.raises(ValidationError):
        turn(verified=True)
    with pytest.raises(ValidationError):
        turn(requests=[request(intent="lookup_patient")])


@pytest.mark.parametrize("private", [
    "202-555-0108", "(202) 555-0108", "+1 202.555.0108", "2025550108",
    "CC-000008", "pat_008", "FAKE-A-00123456", "FAKE-POL-021",
    "member number ABC12345", "clinic ID 551122", "patient ID: ABC-7654",
    "DOB: 1986-04-12", "born on April 12th, 1986", "12/3/1998 is my birthday",
    "532 Pebble Star Avenue, Apt 23B, Larkhaven, ZZ 00000",
    "42 Laneview Rd., Apt 3, Larkhaven ZZ 00000", "PO Box 5432",
])
def test_private_text_and_clinical_dates(private):
    clinical = "Injury 2026-12-01, surgery on 9/24/2026, appointment January 6, 2027."
    masked = build_prompt(private + ". " + clinical).masked_message
    assert private not in masked
    assert clinical in masked
    if "Larkhaven" in private:
        assert "Larkhaven" not in masked and "00000" not in masked


def test_one_pass_and_nested_context():
    context = {
        "known_people": [{"ref": "caller", "dob": "2012-10-10", "phone": 2025550108}],
        "known_facts": {"memo": "pat_008 {{OPTIONS_JSON}}", "address": "apartment 11"},
        "pending_question": {"field": "date_of_birth"}, "options_shown": ["<appointment>"],
    }
    p = build_prompt('1986-04-12 "hi"\n{{OPTIONS_JSON}} </caller_message>', context)
    assert p.developer_message == (Path(__file__).parents[1] / "prompts/turn_extraction.txt").read_text()
    assert p.user_message.count("</caller_message>") == 1
    assert p.user_message.count("{{OPTIONS_JSON}}") == 2
    assert r"\u003cappointment>" in p.user_message
    assert r"\u003c/caller_message>" in p.user_message
    for raw in ("1986-04-12", "2012-10-10", "2025550108", "pat_008", "apartment 11"):
        assert raw not in p.user_message
    rendered = json.loads(p.user_message.split("<session_context>")[1].split("</session_context>")[0])
    assert rendered["options_shown"] == ["<appointment>"]
    assert "2026-12-23" in rendered["clinic_now"]
    assert rendered["pending_proposal"] is None
    assert json.loads(p.user_message.split("<caller_message>")[1].split("</caller_message>")[0]) == p.masked_message
    assert context["known_people"][0]["dob"] == "2012-10-10"


def test_both_design_examples_and_date_correction():
    data = json.loads(Path(__file__).with_name("turn_examples.json").read_text())
    corrected, booking = map(TurnExtraction.model_validate, data)
    text = "Actually, sorry, it was four months ago."
    assert validate_quotes(corrected, text)[0].corrections[0].ref == "s1"
    update = adapt(corrected, text)
    assert update.intent is None and update.answers == {"recent_surgery": False}
    text = "My shoulder hurt last year but it's fine now. My knee hurts today. Maybe it's from running. Can I see Dr. Sam?"
    plan = adapt(booking, text)
    assert plan.intent == "book" and plan.ask_for is None
    assert plan.answers == dict(body_part="knee", has_symptoms=True, new_injury="uncertain",
                                pain_days=0, requested_provider_id="prov_sam")


@pytest.mark.parametrize("answer,expected", [
    ("not_stated", {}), ("no", {"new_injury": False, "functional_problem": False, "worsening_or_cannot_wait": False}),
    ("uncertain", {"new_injury": "uncertain"}), ("yes", {"new_injury": True, "functional_problem": True, "worsening_or_cannot_wait": True}),
])
def test_answer_meanings(answer, expected):
    data = turn(concerns=[concern(injury=answer, limits_function=answer, worsening=answer)], requests=[request()])
    assert adapt(data).answers == dict(body_part="knee", has_symptoms=True, **expected)
    if answer == "uncertain":
        assert adapt(data, injury_already_asked=True).answers["new_injury"] == "still_unsure"


def test_two_people_two_requests():
    data = turn(people=[dict(ref="p2", relationship="child", stated_age=15)],
                concerns=[concern(), concern(ref="c2", person_ref="p2", body_part="hip", quote="hip")],
                surgeries=[surgery(when(), person_ref="p2")],
                requests=[request(), request(ref="r2", person_ref="p2", concern_ref="c2")])
    text = "book my knee, also book my daughter's hip, she had surgery yesterday"
    assert adapt(data, text).answers == dict(body_part="knee", has_symptoms=True)
    child = adapt_turn(data, text, person_ref="p2", request_ref="r2")
    assert child.answers == dict(body_part="hip", has_symptoms=True, recent_surgery=True)
    assert adapt(data, text, request_ref="r2").intent is None


def test_no_mixing_requests_or_appointments():
    data = turn(requests=[
        request(intent="records", quote="records", concern_ref=None, deadline_stated="no"),
        request(intent="reschedule", ref="r2", quote="move", concern_ref=None,
                preferred_when=when(kind="tomorrow", words="tomorrow"), appointment_words="my Monday visit")])
    text = "send records and move my Monday visit to tomorrow"
    assert adapt(data, text).ask_for == "request_ref"
    assert adapt(data, text, request_ref="r1").answers == {"deadline_stated": False}
    assert adapt(data, text, request_ref="r2").ask_for == "appointment_id"
    appointments = [dict(id="appt_demo", body_part="knee",
                         starts_at=datetime.fromisoformat("2026-12-28T10:00:00-05:00"))]
    move = adapt(data, text, request_ref="r2", appointments=appointments)
    assert move.answers == {"appointment_id": "appt_demo", "requested_date": date(2026, 12, 24)}
    assert adapt(data, text, request_ref="r2", appointments=appointments*2).ask_for == "appointment_id"


@pytest.mark.parametrize("status", ["denied", "resolved", "uncertain"])
def test_noncurrent_concern_and_old_signs(status):
    data = turn(concerns=[concern(status=status)], urgent_signs=[sign(status="past"), sign(status="denied")],
                requests=[request()])
    result = adapt(data, "book knee, no chest pain")
    assert "symptoms" not in result.answers
    if status == "denied":
        assert result.answers["has_symptoms"] is False
    else:
        assert "has_symptoms" not in result.answers


@pytest.mark.parametrize("count,unit,expected", [
    (2, "month", True), (3, "month", None), (4, "month", False),
    (90, "day", True), (91, "day", False), (13, "week", None),
])
def test_surgery_range(count, unit, expected):
    timing = when(kind="ago", amount=count, unit=unit, words=f"{count} {unit}s ago")
    plan = adapt(turn(surgeries=[surgery(timing)]), "surgery " + timing["words"])
    if expected is None:
        assert plan.ask_for == "recent_surgery" and "recent_surgery" not in plan.answers
    else:
        assert plan.answers["recent_surgery"] is expected


def test_invalid_quotes_including_identifiers_are_dropped():
    message = build_prompt("book my knee. Phone 202-555-0123").masked_message
    data = turn(requests=[request(quote="202-555-0123")], concerns=[concern(quote="KNEE")],
                surgeries=[surgery(when())], unclear=[dict(kind="date", quote=" ")],
                corrections=[dict(ref="s1", field="when", quote="invented")])
    cleaned, checks = validate_quotes(data, message)
    assert cleaned == turn() and not checks
    assert adapt_turn(data, message, person_ref="caller").intent is None


def test_urgent_quote_mismatch_and_emergency_precedence():
    bad = sign(quote="not in message")
    blocked = adapt(turn(urgent_signs=[bad], requests=[request()]))
    assert blocked.ask_for == "urgent_sign" and blocked.intent is None
    assert blocked.urgent_checks == (("caller", "chest_pain"),)
    result = adapt(turn(urgent_signs=[bad, sign(sign="hot_swollen_calf", quote="hot calf")]),
                   "hot calf")
    assert result.urgent_checks == blocked.urgent_checks
    assert Clinic(None).preview(result.intent, **result.answers)["action"] == "emergency_services"


def test_only_current_selected_person_signs():
    item = sign(person_ref="p2")
    result = adapt(turn(urgent_signs=[item]), "chest pain")
    assert result.ask_for == "urgent_sign" and "symptoms" not in result.answers
    assert adapt(turn(urgent_signs=[sign(status="uncertain")]), "chest pain").ask_for == "urgent_sign"


def test_unknown_doctor_and_imprecise_appointment_need_clarification():
    assert adapt(turn(requests=[request(concern_ref=None, provider_words="Dr. X")])).ask_for == "requested_provider_id"
    timing = when(kind="from_now", amount=1, unit="week", words="next week")
    assert adapt(turn(requests=[request(concern_ref=None, preferred_when=timing)])).ask_for == "requested_date"


def test_rule_engine_with_handwritten_turn():
    data = turn(concerns=[concern(injury="no", worsening="no", started=when())],
                surgeries=[surgery(None, status="denied_recent", quote="no surgery")],
                requests=[request(provider_words="Dr. Sam", locations=["north"])])
    plan = adapt(data, "book Dr. Sam north, knee since yesterday, no injury, no surgery, stable")
    assert plan.ask_for is None
    result = RuleEngine().evaluate(dict(intent=plan.intent, **plan.answers,
                                        age=28, insurance="in_network", has_imaging=False))
    assert result["decision"] == "search_slots"
    assert result["eligible_provider_ids"] == ["prov_sam"]
    assert result["eligible_location_ids"] == ["loc_north"]


def test_adjacent_date_labels_and_grouped_member_number():
    message = ("surgery 2026-01-01 DOB: 2000-12-03, member no. 123 456 789. "
               "Appointment at the clinic on 2026-12-24.")
    masked = build_prompt(message).masked_message
    assert "2026-01-01" in masked and "2026-12-24" in masked
    assert "2000-12-03" not in masked and "456 789" not in masked


def test_all_fictional_seed_contact_formats():
    path = Path(__file__).parents[1] / "database/data/seed.json"
    for patient in json.loads(path.read_text())["patients"]:
        for field in ("address", "phone", "id", "insurance_id", "policy_id"):
            assert mask_text(patient[field]) in ("[ADDRESS]", "[PHONE]", "[ID]", "[MEMBER]")


def test_correction_only_does_not_invent_action():
    data = turn(concerns=[concern()], corrections=[dict(ref="c1", field="body_part", quote="knee")])
    plan = adapt(data, "actually my knee")
    assert plan.intent is None and plan.answers == dict(body_part="knee", has_symptoms=True)


def test_injury_and_medication_are_separate():
    data = turn(concerns=[concern(injury="yes", injury_when=when(), injury_source="other",
                                  symptoms=["pain", "cannot_bear_weight"], limits_function="yes")],
                requests=[request(), request(ref="r2", intent="refill", concern_ref=None,
                                             quote="refill", medicine_words="Losartan", days_left=0)])
    text = "book, hurt my knee yesterday, cannot bear weight, refill Losartan, none left"
    assert adapt(data, text, request_ref="r1").answers == dict(
        body_part="knee", has_symptoms=True, symptoms=["cannot_bear_weight"],
        new_injury=True, functional_problem=True, injury_source="other", injury_days_ago=1)
    assert adapt(data, text, request_ref="r2").answers == dict(medicine="Losartan", days_left=0)


def test_mismatched_concern_ref_and_withdrawn_request():
    data = turn(concerns=[concern(person_ref="child")], requests=[request()])
    plan = adapt(data)
    assert plan.ask_for == "concern_ref" and not plan.answers
    assert adapt(turn(requests=[request(status="withdrawn")])).intent is None
    assert adapt(turn(conversation_actions=["lookup"])).intent is None


def test_bad_calendar_date_and_approximate_cutoff():
    for timing in (when(kind="calendar_date", day=30, month=2, year=2026),
                   when(kind="calendar_date", day=24, month=9, year=2026, approximate=True)):
        assert adapt(turn(surgeries=[surgery(timing)]), "surgery").ask_for == "recent_surgery"


@pytest.mark.parametrize("text", [
    "for 2 hours my chest hurts when I walk",
    "since 1 hour I cannot breathe on the way",
    "I fell 2 days ago and I can't walk",
    "for 3 days I can't walk on it",
    "since 2 weeks ago I can't drive",
    "had my 1st surgery 3 months ago at the court clinic",
    "2 hours ago chest pain started on my walk",
    "1 hour ago my foot went blue on the drive",
    "3 days after surgery my calf is hot and swollen and I can't walk",
    "my leg is bleeding a lot, 1 hour now, I can't walk",
    "it's been 3 weeks, no way it's getting better",
    "1 week ago I twisted it on the street",
    "I saw 2 doctors already and Dr Sam said rest",
    "had a CT scan 2 weeks ago, still can't walk",
    "my 1st appointment was 3 weeks ago",
    "3 weeks in a cast and I still can't walk",
    "fell on 2 steps at the town square yesterday",
    "hurt my ankle 4 days ago on the hiking trail",
    "2 days ago I tripped in the parking court",
    "my knee locks after 10 minutes of walking",
    "swelling all over the place for 2 days",
    "took 2 pills this morning, pain is 7 out of 10",
    "I can't put weight on it, 1 day now",
    "for 5 days the incision is red and I have a fever of 101.8",
])
def test_address_mask_preserves_clinical_text(text):
    assert mask_text(text) == text


@pytest.mark.parametrize("prefix,address", [
    ("I live at ", "12 Oak St"),
    ("", "12 Oak Street Apt 4"),
    ("my address is ", "7 elm road, Larkhaven, ZZ 00000"),
    ("", "532 Pebble Star Avenue, Apt 23B, Larkhaven, ZZ 00000"),
    ("", "42 Laneview Rd., Apt 3, Larkhaven ZZ 00000"),
    ("", "PO Box 5432"),
    ("I live at ", "9 harbor way"),
    ("my address is ", "88 river drive apt 2"),
    ("send it to ", "15 Maple Ct, Larkhaven, ZZ 00000"),
    ("address: ", "301 north place, unit 5"),
    ("we moved to ", "4 Birch Lane"),
    ("she lives at ", "77 Kings Terrace, Larkhaven"),
    ("", "12 Oak St"),
    ("", "532 Pebble Star Avenue"),
    ("", "7 elm road, Larkhaven"),
    ("", "7 elm road, ZZ 00000"),
    ("", "7 elm road 00000"),
    ("", "7 elm road, apartment 3"),
    ("", "7 elm road suite 6"),
    ("", "7 elm road, unit 4"),
])
def test_address_mask_requires_address_evidence(prefix, address):
    assert mask_text(prefix + address) == prefix + "[ADDRESS]"


def test_address_and_urgent_sign_in_same_message():
    clinical = "for 2 hours my chest hurts when I walk"
    masked = mask_text("I live at 12 Oak St and " + clinical)
    assert "12 Oak St" not in masked
    assert masked == "I live at [ADDRESS] and " + clinical


def test_address_mask_preserves_chest_pain_in_prompt():
    prompt = build_prompt("for 2 hours my chest hurts when I walk")
    assert "chest hurts" in prompt.user_message


def test_seed_addresses_are_fully_masked():
    path = Path(__file__).parents[1] / "database/data/seed.json"
    for patient in json.loads(path.read_text())["patients"]:
        assert mask_text(patient["address"]) == "[ADDRESS]"


@pytest.mark.parametrize("text,expected", [
    ("I live at 12 Oak St, Cannot breathe.", "I live at [ADDRESS], Cannot breathe."),
    ("I live at 12 Oak St, Chest pain.", "I live at [ADDRESS], Chest pain."),
    ("12 Oak St, Chest.", "[ADDRESS], Chest."),
    ("I live at 12 Oak St, Bleeding Badly.", "I live at [ADDRESS], Bleeding Badly."),
    ("I live at 12 Oak St, chest pain, im scared", "I live at [ADDRESS], chest pain, im scared"),
    ("I live at 12 Oak St, Chest pain, OK", "I live at [ADDRESS], Chest pain, OK"),
    ("12 Oak Street Apt 4, Cannot breathe", "[ADDRESS], Cannot breathe"),
    ("I live at 12 Oak St, Springfield and my chest hurts",
     "I live at [ADDRESS], Springfield and my chest hurts"),
    ("send it to 15 Maple Ct, Larkhaven, ZZ 00000, my chest hurts", "send it to [ADDRESS], my chest hurts"),
    ("77 Kings Terrace, Larkhaven.", "[ADDRESS]."),
])
def test_address_mask_stops_before_symptoms(text, expected):
    assert mask_text(text) == expected


def test_address_and_symptom_reach_the_model_together():
    prompt = build_prompt("I live at 12 Oak St, Cannot breathe.")
    assert "12 Oak St" not in prompt.user_message
    assert "Cannot breathe" in prompt.user_message
