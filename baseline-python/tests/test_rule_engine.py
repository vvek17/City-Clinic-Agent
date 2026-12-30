from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from src.rule_engine import Request, RuleEngine, load_rules


@pytest.fixture
def engine():
    return RuleEngine(load_rules())


def book(engine, **changes):
    if not changes.get("symptoms") and changes.get("intent") != "reschedule":
        changes.setdefault("has_symptoms", False)
    return engine.evaluate({"intent": "book",
                            "age": 28, "insurance": "in_network", "body_part": "knee",
                            "has_imaging": False, **changes})


@pytest.mark.parametrize("age,expected", [(11,"refer_children_hospital"),(12,"minor"),(17,"minor"),(18,"adult")])
def test_age(engine, age, expected):
    assert engine.check_age(age)["decision"] == expected


def test_guardian_and_dob(engine):
    assert book(engine, age=12)["missing_field"] == "guardian_confirmed"
    assert book(engine, age=17, guardian_confirmed=True)["eligible_provider_ids"] == ["prov_ram"]
    assert book(engine, age=None, date_of_birth="2008-12-23")["eligible_provider_ids"] == ["prov_sam"]
    assert book(engine, age=11)["booking_allowed"] is False


@pytest.mark.parametrize("flag", load_rules()["emergency_flags"] + ["cold_limb","blue_limb"])
def test_emergency_precedes_everything(engine, flag):
    out = engine.evaluate({"symptoms":["knee_pain",flag], "recent_surgery":True, "age":9, "injury_source":"work"})
    assert out["action"] == "emergency_services"
    assert out["queue_id"] == "nurse_triage"
    assert out["booking_allowed"] is False


def test_multiple_flags(engine):
    assert engine.check_emergency([])["decision"] == "continue"
    assert engine.check_emergency(["chest_pain","open_fracture","chest_pain"])["matched_flags"] == ["chest_pain","open_fracture"]


@pytest.mark.parametrize("days", [0, 1, 89, 90, 91, -1])
def test_surgery_window(engine, days):
    day = date(2026,12,23) - timedelta(days=days)
    out = engine.evaluate({"intent":"book","symptoms":["pain"],"surgery_dates":[day],"recent_surgery":False,
                           "worsening_or_cannot_wait":True,"now":"2026-12-23T20:00:00-05:00"})
    if 0 <= days <= 90:
        assert out["queue_id"] == "nurse_triage"
    else:
        assert out["queue_id"] == "provider_staff"
        assert out["urgency"] == "urgent" and out["provider_id"] is None


def test_symptom_order(engine):
    assert book(engine, symptoms=["pain"])["missing_field"] == "recent_surgery"
    assert book(engine, symptoms=["pain"], recent_surgery=False)["missing_field"] == "worsening_or_cannot_wait"
    assert book(engine, symptoms=["pain"], new_injury=True)["missing_field"] == "injury_source"
    assert book(engine, symptoms=["pain"], recent_surgery=True, new_injury=True)["queue_id"] == "nurse_triage"
    stable = book(engine, symptoms=["pain"],new_injury=False,recent_surgery=False,worsening_or_cannot_wait=False,existing_appointment_id="a1")
    assert "mention_existing_visit" in stable["rules_triggered"]


@pytest.mark.parametrize("source,queue", [("work","workers_comp_coordinator"),("personal_injury","personal_injury_intake"),
                                          ("car_accident","personal_injury_intake")])
def test_injury_source(engine,source,queue):
    assert engine.evaluate({"intent":"book","injury_source":source})["queue_id"] == queue


@pytest.mark.parametrize("days,functional,kind",[(7,True,"acute"),(8,True,"routine"),(2,False,"routine")])
def test_injury(engine, days, functional, kind):
    out = book(engine, body_part="ankle", injury_days_ago=days, pain_days=days, injury_source="other",functional_problem=functional)
    assert out["slot_type"] == kind
    assert out["arrival_minutes"] == 30
    if kind=="acute":
        assert out["eligible_provider_ids"] == ["app_dan","app_sue"]
        assert out["eligible_location_ids"] == ["loc_north","loc_south"]


def test_acute_limits(engine):
    q = dict(body_part="ankle", injury_days_ago=1,injury_source="other",symptoms=["major_swelling"])
    assert book(engine,**q,pain_days=43)["slot_type"] == "routine"
    q["pain_days"] = 1
    assert book(engine,**q,now="2026-12-23T07:29:00-05:00")["decision"] == "wait"
    assert book(engine,**q,requested_date="2026-12-24")["decision"] == "ask"
    assert book(engine,**q,age=14,guardian_confirmed=True)["decision"] == "flag_unknown"
    assert book(engine,**{**q,"injury_days_ago":43})["decision"] == "flag_unknown"


@pytest.mark.parametrize("part,pid",[("knee","prov_sam"),("hip","prov_kim"),("knee_replacement","prov_kim"),
                                     ("shoulder","prov_ana"),("forearm","prov_ben"),("wrist_fracture","prov_ram")])
def test_scope(engine,part,pid):
    assert book(engine,body_part=part)["eligible_provider_ids"] == [pid]


def test_scope_uncertainty_and_continuity(engine):
    assert book(engine,problem="shoulder_fracture")["decision"] == "flag_unknown"
    assert book(engine,treating_surgeon_id="prov_kim")["eligible_provider_ids"] == ["prov_kim"]
    out = book(engine,body_part="shoulder",requested_provider_id="prov_sam")
    assert "offer_front_desk" in out["rules_triggered"]
    out = book(engine,body_part="shoulder",last_visit_date="2026-07-10",intent="follow_up",
               treating_surgeon_id="prov_ana",last_app_id="app_max")
    assert out["eligible_provider_ids"] == ["app_max","app_nia"]


def test_calendar_and_imaging(engine):
    assert book(engine,body_part="hip",location_ids=["loc_west"])["queue_id"]=="front_desk"
    assert book(engine,body_part="neck")["queue_id"]=="provider_staff"
    assert book(engine,body_part="neck",has_imaging=True,imaging_date="2026-06-23")["arrival_minutes"]==20
    assert book(engine,body_part="neck",has_imaging=True,imaging_date="2026-06-22")["decision"]=="case"
    assert book(engine,requested_date="2026-12-25")["decision"]=="ask"
    assert book(engine,requested_date="2026-12-28")["decision"]=="ask"
    assert book(engine,body_part="hand",requested_date="2026-12-28")["eligible_location_ids"]==["loc_south"]
    assert book(engine,body_part="sports",requested_date="2027-01-08")["decision"]=="ask"
    assert engine.calculate_arrival("loc_south","new",True)==30
    assert engine.calculate_arrival("loc_south","follow_up",False)==20
    assert engine.calculate_arrival("loc_north","follow_up",False)==15


def test_three_year_boundary(engine):
    assert book(engine,last_visit_date="2023-12-23")["visit_type"]=="new"
    assert book(engine,last_visit_date="2023-12-24")["visit_type"]=="evaluation"


@pytest.mark.parametrize("days,urgency",[(0,"urgent"),(2,"urgent"),(3,"routine")])
def test_refill(engine,days,urgency):
    out = engine.evaluate(dict(intent="refill",days_left=days,prescriber_id="prov_ram"))
    assert (out["urgency"], out["provider_id"]) == (urgency,"prov_ram")


def test_case_handling(engine):
    assert engine.evaluate({"intent":"refill"})["missing_field"]=="days_left"
    assert engine.evaluate({"intent":"records","deadline_stated":True,"is_legal_request":False})["urgency"]=="urgent"
    for key,policy in engine.rules["cases"].items():
        facts = {"intent": key, "days_left": 4}
        if key == "records_referral_forms":
            facts.update(deadline_stated=False, is_legal_request=False)
        assert engine.evaluate(facts)["queue_id"]==policy["queue"]
    out = engine.evaluate(dict(intent="pharmacy_or_other_office",now="2026-12-24T17:00:00-05:00"))
    assert out["decision"]=="case" and out["due_date"]=="2026-12-28"
    assert engine.evaluate({"intent":"unknown"})["decision"]=="unsupported"


def test_insurance(engine):
    for plan,expected in engine.rules["insurance"].items():
        assert book(engine,insurance=plan)["decision"]==expected
    assert engine.evaluate({"intent":"insurance","insurance":"public_out_of_network"})["in_network"] is False


def test_operations(engine):
    assert engine.evaluate(dict(intent="cancel",existing_appointment_id="demo"))["operation"]=="cancel"
    out=book(engine,intent="reschedule",body_part="elbow",existing_provider_id="prov_ben",
             requested_provider_id="prov_ana",existing_appointment_id="demo")
    assert out["eligible_provider_ids"]==["prov_ben"]


@pytest.mark.parametrize("invalid",[{"age":-1},{"functional_problem":"false"},{"days_left":-1},{"unexpected":True}])
def test_input_validation(invalid):
    with pytest.raises(ValidationError):
        Request.model_validate(invalid)


def test_new_patient_cannot_use_short_app_followup(engine):
    out = book(engine, intent="follow_up", body_part="shoulder",
               treating_surgeon_id="prov_ana", last_app_id="app_max")
    assert out["eligible_provider_ids"] == ["prov_ana"]
    assert out["visit_minutes"] == 30


def test_reschedule_scope_conflict(engine):
    out = book(engine, intent="reschedule", existing_appointment_id="demo",
               body_part="shoulder", existing_provider_id="prov_sam")
    assert out["decision"] == "flag_unknown"


def test_guardian_delegate_needs_verified_guardian(engine):
    plan = engine.evaluate({"intent": "guardian_delegate"})
    assert plan["decision"] == "ask"
    assert plan["question"] == "A parent or guardian needs to take part. Can one join us now?"
    verified = engine.evaluate({"intent": "guardian_delegate", "guardian_confirmed": True})
    assert verified["decision"] == "case"
    assert verified["queue_id"] == "front_desk"
