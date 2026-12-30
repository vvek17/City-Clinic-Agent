"""Run with RUN_CLINIC_DB_TESTS=1. Only a newly created scratch database is modified."""
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

if os.getenv("RUN_CLINIC_DB_TESTS") != "1":
    pytest.skip("Set RUN_CLINIC_DB_TESTS=1 to run isolated PostgreSQL tests", allow_module_level=True)

from src import database as db
from src import registration as reg
from src.clinic import Clinic
from src.main import main
from database.load_seed import sql

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module", autouse=True)
def scratch():
    yield from temporary_database()


@pytest.fixture
def race_database(scratch):
    # Both threads commit independently. Drop their entire database after the race.
    yield from temporary_database()


def temporary_database():
    # A random database keeps even the race test away from the working demo.
    name = "clinic_test_" + uuid4().hex
    with pytest.MonkeyPatch.context() as env:
        env.setenv("PGHOST", os.getenv("PGHOST", "localhost"))
        env.setenv("PGDATABASE", name)
        subprocess.run(["createdb", name], check=True)
        try:
            subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-f", str(ROOT/"database/schema.sql")], check=True)
            subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1"], input="\n".join(sql()), text=True, check=True)
            yield
        finally:
            subprocess.run(["dropdb", name], check=True)


@pytest.fixture
def session():
    with db.connect_database() as conn, conn.cursor() as cursor:
        with conn.transaction(force_rollback=True):
            yield Clinic(cursor)


def login(clinic):
    clinic.verify("pat_008", "2007-07-16", "202-555-0108")


def test_guardian_and_phone(session):
    assert db.count_phone_matches(session.cursor, "202-555-0134") == 3
    with pytest.raises(PermissionError):
        session.verify("pat_005", "2012-10-10", "202-555-0134")
    with pytest.raises(PermissionError):
        session.appointments()
    session.verify("pat_005","2012-10-10","202-555-0134","pat_034","1971-11-04")
    assert session.preview("book",has_symptoms=False,body_part="shoulder")["decision"]=="existing_visit"
    assert db.get_patient_history(session.cursor,"pat_005")["medicines"]
    with pytest.raises(PermissionError):
        session.verify("pat_005","2012-10-10","202-555-0134","pat_013","1989-05-31")
    with pytest.raises(PermissionError):
        session.preview("book",body_part="knee")


def test_no_lookup_for_emergency(session):
    assert session.preview("book",symptoms=["chest_pain"])["decision"]=="emergency"
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)


def test_surgery_and_imaging(session):
    session.verify("pat_009","1966-04-17","202-555-0109")
    assert session.preview("book",body_part="back")["queue_id"]=="nurse_triage"
    login(session)
    assert session.preview("book",has_symptoms=False,body_part="neck")["queue_id"]=="provider_staff"
    session.verify("pat_019","1963-05-29","202-555-0119")
    assert session.preview("book",has_symptoms=False,body_part="back")["decision"]=="existing_visit"


def test_coverage(session):
    session.verify("pat_011","2005-10-19","202-555-0111")
    assert session.preview("book",body_part="knee")["decision"]=="decline_insurance"
    with pytest.raises(ValueError):
        session.preview("book",insurance="in_network")


def test_acute_slot(session):
    session.verify("pat_007","2008-05-28","202-555-0107")
    slots=session.preview("book",body_part="ankle",injury_source="other",injury_days_ago=1,
                          functional_problem=True,pain_days=1)["slots"]
    assert [(s["provider_id"],s["location_id"],s["arrival_minutes"]) for s in slots]==[("app_dan","loc_south",30)]


def test_booking_and_reuse(session):
    login(session)
    slot=session.preview("book",has_symptoms=False,body_part="knee")["slots"][0]
    with pytest.raises(PermissionError):
        session.confirm(confirmed=False,slot_id=slot["id"])
    assert not session.appointments()
    session.preview("book",has_symptoms=False,body_part="knee")
    with pytest.raises(ValueError):
        session.confirm(confirmed=True,slot_id="not_offered")
    session.preview("book",has_symptoms=False,body_part="knee")
    aid=session.confirm(confirmed=True,slot_id=slot["id"])
    assert session.appointments()[0]["id"]==aid
    assert session.preview("book",has_symptoms=False,body_part="knee")["decision"]=="existing_visit"
    session.preview("cancel",appointment_id=aid)
    session.confirm(confirmed=True)
    assert not session.appointments()
    session.preview("book",has_symptoms=False,body_part="knee")
    assert session.confirm(confirmed=True,slot_id=slot["id"])!=aid


def test_reschedule_and_ownership(session):
    login(session)
    with pytest.raises(PermissionError):
        session.preview("cancel",appointment_id="appt_006")
    session.verify("pat_014","1991-08-26","202-555-0114")
    plan=session.preview("reschedule",appointment_id="appt_006")
    assert {s["provider_id"] for s in plan["slots"]}=={"prov_ben"}
    slot=plan["slots"][0]
    session.confirm(confirmed=True,slot_id=slot["id"])
    assert session.appointments()[0]["slot_id"]==slot["id"]
    session.cursor.execute("SELECT status FROM slots WHERE id='slot_0047'")
    assert session.cursor.fetchone()["status"]=="open"


def test_rollback(session,monkeypatch):
    session.verify("pat_014","1991-08-26","202-555-0114")
    slot=session.preview("reschedule",appointment_id="appt_006")["slots"][0]
    def fail(*args):
        raise ValueError("simulate failure during release")
    monkeypatch.setattr(db,"release_slot",fail)
    with pytest.raises(ValueError,match="simulate"):
        session.confirm(confirmed=True,slot_id=slot["id"])
    assert session.appointments()[0]["slot_id"]=="slot_0047"
    session.cursor.execute("SELECT status FROM slots WHERE id=%s",(slot["id"],))
    assert session.cursor.fetchone()["status"]=="open"


def test_prescriber_and_case(session):
    session.verify("pat_020","1959-04-22","202-555-0120")
    plan=session.preview("refill",medicine="Losartan",days_left=2)
    assert plan["urgency"]=="urgent"
    cid=session.confirm(confirmed=True)
    session.cursor.execute("SELECT provider_id FROM cases WHERE id=%s",(cid,))
    assert session.cursor.fetchone()["provider_id"]=="prov_ram"
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)


def test_menu_reuses_cursor(monkeypatch,capsys):
    connect = db.connect_database
    opened = []
    def counted():
        conn=connect()
        opened.append(conn)
        return conn
    monkeypatch.setattr(db,"connect_database",counted)
    answers=iter(["","pat_008","202-555-0108","2007-07-16","no","list","book","knee","no","no","","quit"])
    monkeypatch.setattr("builtins.input",lambda prompt:next(answers))
    main()
    assert "search_slots" in capsys.readouterr().out
    assert len(opened)==1 and opened[0].closed


def test_competing_bookings(race_database):
    # Two independent callers need separate sessions. Within each one the
    # connection and cursor are reused, just like the main program.
    barrier=Barrier(2,timeout=10)
    def attempt(credentials):
        with db.connect_database() as conn, conn.cursor() as cursor:
            clinic=Clinic(cursor)
            clinic.verify(*credentials)
            slot=clinic.preview("book",has_symptoms=False,body_part="knee")["slots"][0]
            barrier.wait()
            try:
                clinic.confirm(confirmed=True,slot_id=slot["id"])
                return slot["id"],True
            except ValueError:
                return slot["id"],False
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(attempt,[("pat_008","2007-07-16","202-555-0108"),
                                       ("pat_018","2000-08-02","202-555-0118")]))
    assert results[0][0]==results[1][0]
    assert sum(success for _,success in results)==1


def test_referral_only(session):
    session.verify("pat_001","2018-04-23","202-555-0113","pat_013","1989-05-31")
    assert session.preview("book",body_part="knee")["decision"]=="refer_children_hospital"
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)


def test_unverified_and_stale_offers(session):
    with pytest.raises(PermissionError):
        session.preview("billing_amount")
    login(session)
    offer=session.preview("book",has_symptoms=False,body_part="shoulder")["slots"][0]
    session.cursor.execute("UPDATE slots SET status='blocked',block_reason='test' WHERE id=%s",(offer["id"],))
    with pytest.raises(ValueError):
        session.confirm(confirmed=True,slot_id=offer["id"])
    assert not session.appointments()


def test_legal_records(session):
    login(session)
    plan=session.preview("records",is_legal_request=True,deadline_stated=True)
    assert plan["queue_id"]=="referrals"
    cid=session.confirm(confirmed=True)
    session.cursor.execute("SELECT case_type,urgency,is_legal_request FROM cases WHERE id=%s",(cid,))
    assert session.cursor.fetchone()==dict(case_type="records", urgency="urgent", is_legal_request=True)


# These tests use the same disposable database as the scheduling tests.


def person(first="Vera", last="Shah", dob="1949-09-20", phone="202-555-0121"):
    return reg.Identity(first_name=first, last_name=last, date_of_birth=dob, phone=phone)


def test_returning_patient_keeps_history(session):
    assert reg.identify_by_name(session, person("vera"))
    visit = reg.visit_summary(session)
    assert visit["clinic_id"] == "CC-000021"
    assert str(visit["last_visit"]) == "2022-12-23"
    assert visit["body_part"] == "knee" and visit["classification"] == "new"
    session.verify(visit["clinic_id"], "1949-09-20", "202-555-0121")
    assert session.patient_id == "pat_021"
    assert reg.visit_summary(session) == visit


@pytest.mark.parametrize("details", [dict(phone="202-555-0199"), dict(first="Verra"), dict(dob="1949-09-21")])
def test_partial_match_hides_previous_chart(session, details):
    login(session)
    with pytest.raises(PermissionError):
        reg.identify_by_name(session, person(**details))
    with pytest.raises(PermissionError):
        reg.visit_summary(session)


def test_family_history(session):
    child = person("Ella", "Garcia", "2012-10-10", "202-555-0134")
    guardian = person("Ivan", "Ali", "1971-11-04", child.phone)
    with pytest.raises(PermissionError):
        reg.identify_by_name(session, child)
    assert reg.identify_by_name(session, child, guardian)
    visit = reg.visit_summary(session)
    assert str(visit["last_visit"]) == "2026-08-25"
    assert visit["body_part"] == "shoulder"
    session.verify("CC-000005", child.date_of_birth, child.phone, "CC-000034", guardian.date_of_birth)
    assert reg.visit_summary(session) == visit


def new_form(session, dob="1990-01-02"):
    login(session)
    profile = reg.read_profile(session).model_copy(update={
        "phone":"202-555-0198", "insurance_plan_id":"ins_a",
        "email":"test@example.com", "insurance_id":"FAKE-A-99999999",
    })
    return reg.Intake(identity=person("Test", "Fiction", dob, profile.phone),
                      profile=profile, primary_body_part="knee", medicines=["Demo medicine"],
                      allergies=[], medical_history=[])


def test_registration_and_duplicate(session):
    form = new_form(session)
    with pytest.raises(PermissionError):
        reg.register(session, form)
    assert not reg.identify_by_name(session, form.identity)
    number = reg.register(session, form, confirmed=True)
    assert reg.visit_summary(session)["last_visit"] is None
    assert session.preview("book", body_part="knee")["queue_id"] == "front_desk"
    session.verify(number, form.identity.date_of_birth, form.identity.phone)
    assert reg.read_profile(session) == form.profile
    with pytest.raises(ValueError, match="existing record"):
        reg.register(session, form, confirmed=True)


def test_age_limits(session):
    with pytest.raises(PermissionError):
        reg.register(session, new_form(session, "2020-04-01"), confirmed=True)
    form = new_form(session, "2011-02-01")
    with pytest.raises(PermissionError):
        reg.register(session, form, confirmed=True)
    form.guardian = person("Ivan", "Ali", "1971-11-04", "202-555-0134")
    form.identity.phone = form.profile.phone = form.guardian.phone
    form.profile.insurance_plan_id = "ins_b"
    form.profile.insurance_id = "FAKE-B-99999999"
    number = reg.register(session, form, confirmed=True)
    with pytest.raises(PermissionError):
        session.verify(number, form.identity.date_of_birth, form.identity.phone)
    assert reg.identify_by_name(session, form.identity, form.guardian)


def test_profile_confirmation(session):
    assert reg.identify_by_name(session, person())
    original = reg.read_profile(session)
    changed = original.model_copy(update={"phone":"202-555-0199"})
    with pytest.raises(PermissionError):
        reg.update_profile(session, original, changed)
    assert reg.read_profile(session) == original
    reg.update_profile(session, original, changed, confirmed=True)
    assert reg.read_profile(session) == changed
    with pytest.raises(ValueError, match="Profile changed"):
        reg.update_profile(session, original, original, confirmed=True)
    with pytest.raises(PermissionError):
        session.verify("CC-000021", "1949-09-20", original.phone)


def test_menu_name_lookup(monkeypatch, capsys):
    answers = iter(["", "", "Vera", "Shah", "1949-09-20", "202-555-0121", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    main()
    output = capsys.readouterr().out
    assert "CC-000021" in output and "knee" in output and "Welcome back" in output


def test_menu_decline_registration(monkeypatch, capsys):
    answers = iter(["", "", "Test", "Fiction", "1990-01-02", "202-555-0198", "yes", "yes",
                    "test@example.com", "42 Demo Lane", "Sam Fiction", "friend", "202-555-0199",
                    "English", "no", "", "ins_a", "FAKE-A-99999999", "knee", "", "", "", "no"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    main()
    assert "Nothing saved" in capsys.readouterr().out


def test_all_seed_ids_round_trip(session):
    session.cursor.execute("SELECT id FROM patients ORDER BY id")
    ids = [row["id"] for row in session.cursor.fetchall()]
    numbers = [reg.clinic_id(pid) for pid in ids]
    assert len(set(numbers)) == len(ids) == 50
    assert [reg.database_id(number) for number in numbers] == ids


def test_changed_insurance_needs_review(session):
    assert reg.identify_by_name(session, person())
    before = reg.read_profile(session)
    after = before.model_copy(update={"insurance_plan_id":"ins_a","insurance_id":"FAKE-A-99887766"})
    reg.update_profile(session, before, after, confirmed=True)
    assert db.get_insurance(session.cursor, session.patient_id)["eligibility_status"] == "pending"
    assert session.preview("book", body_part="knee")["queue_id"] == "front_desk"


def test_returning_demo(session):
    # Run twice to check that a second import never duplicates the history.
    script = (ROOT / "database/data/returning_demo.sql").read_text()
    for expected in (5, 0):
        with session.cursor.connection.transaction():
            session.cursor.execute(script)
            session.cursor.execute("SELECT count(*) AS total FROM demo_added")
            assert session.cursor.fetchone()["total"] == expected
            session.cursor.execute("DROP TABLE pg_temp.demo_added, pg_temp.demo_history")
    session.cursor.execute("SELECT * FROM patients WHERE id BETWEEN 'pat_051' AND 'pat_055' ORDER BY id")
    people = session.cursor.fetchall()
    assert len(people) == 5
    for index, row in enumerate(people):
        identity = person(row["first_name"], row["last_name"], row["date_of_birth"], row["phone"])
        assert reg.identify_by_name(session, identity)
        visit = reg.visit_summary(session)
        assert visit["last_visit"].year == 2021 + index
        assert visit["body_part"] == row["primary_body_part"]
        assert visit["classification"] == ("new" if index < 3 else "established")
        session.verify(visit["clinic_id"], identity.date_of_birth, identity.phone)
        assert session.patient_id == row["id"]
        assert not session.appointments()
        assert reg.read_profile(session).phone == row["phone"]


def test_unknown_symptom_checks_verified_chart_before_clarification(session):
    session.verify("pat_009", "1966-04-17", "202-555-0109")
    plan = session.preview("book", symptoms=["swelling"], recent_surgery=False)
    assert plan["decision"] == "transfer"
    assert plan["queue_id"] == "nurse_triage"
    login(session)
    assert session.preview("book", symptoms=["swelling"])["missing_field"] == "recent_surgery"
    assert session.preview("book", symptoms=["swelling"], recent_surgery=False)["missing_field"] == "symptoms"


# Step 2. The session fixture rolls all changes back in the temporary database.
@pytest.mark.parametrize("guardian", [(), ("pat_034", "1971-11-04")])
def test_missing_guardian_link_needs_staff(session, guardian):
    session.cursor.execute("UPDATE patients SET guardian_patient_id=NULL WHERE id='pat_005'")
    login(session)
    with pytest.raises(PermissionError, match="front desk staff"):
        session.verify("pat_005", "2012-10-10", "202-555-0134", *guardian)
    assert session.patient_id is None
    with pytest.raises(PermissionError):
        session.appointments()


def test_missing_link_by_name_needs_staff(session):
    session.cursor.execute("UPDATE patients SET guardian_patient_id=NULL WHERE id='pat_005'")
    child = person("Ella", "Garcia", "2012-10-10", "202-555-0134")
    with pytest.raises(PermissionError, match="front desk staff"):
        reg.identify_by_name(session, child)
    assert session.patient_id is None


@pytest.mark.parametrize("guardian_id, birthday", [
    ("pat_013", "1971-11-04"),  # Right birthday, wrong ID.
    ("pat_034", "1971-11-05"),  # Right ID, wrong birthday.
    ("pat_034", None),
    (None, "1971-11-04"),
])
def test_both_guardian_credentials_required(session, guardian_id, birthday):
    with pytest.raises(PermissionError):
        session.verify("pat_005", "2012-10-10", "202-555-0134", guardian_id, birthday)
    assert session.patient_id is None


def test_guardian_must_have_turned_18(session):
    # Tomorrow's 18th birthday is too late. Today's birthday qualifies.
    for birthday in ("2008-12-24", "2008-12-23"):
        session.cursor.execute("UPDATE patients SET date_of_birth=%s WHERE id='pat_034'", (birthday,))
        credentials = ("pat_005", "2012-10-10", "202-555-0134", "pat_034", birthday)
        if birthday == "2008-12-24":
            with pytest.raises(PermissionError, match="front desk staff"):
                session.verify(*credentials)
            assert session.patient_id is None
        else:
            session.verify(*credentials)
            assert session.patient_id == "pat_005"


def test_patient_turning_18_today_needs_no_guardian(session):
    session.cursor.execute("UPDATE patients SET date_of_birth='2008-12-23' WHERE id='pat_008'")
    session.verify("pat_008", "2008-12-23", "202-555-0108")
    assert session.preview("book",has_symptoms=False, body_part="knee")["decision"] == "search_slots"


def test_recheck_guardian_before_saving(session):
    session.verify("pat_005", "2012-10-10", "202-555-0134", "pat_034", "1971-11-04")
    assert session.preview("billing_amount")["decision"] == "case"
    session.cursor.execute("UPDATE patients SET guardian_patient_id=NULL WHERE id='pat_005'")
    with pytest.raises(PermissionError, match="front desk staff"):
        session.confirm(confirmed=True)
    assert session.patient_id is None


def schedule_snapshot(cursor):
    # Compare every saved appointment and slot, including statuses and times.
    cursor.execute("SELECT * FROM appointments ORDER BY id")
    appointments = cursor.fetchall()
    cursor.execute("SELECT * FROM slots ORDER BY id")
    return appointments, cursor.fetchall()


@pytest.mark.parametrize("action", ["book", "cancel", "reschedule"])
def test_discard_offer_preserves_sign_in_and_schedule(session, action):
    if action == "book":
        login(session)
        answers = {"body_part": "knee", "has_symptoms": False}
    else:
        session.verify("pat_014", "1991-08-26", "202-555-0114")
        answers = {"appointment_id": "appt_006"}

    original_id = session.patient_id
    before = schedule_snapshot(session.cursor)
    plan = session.preview(action, **answers)
    assert plan["decision"] == ("cancel" if action == "cancel" else "search_slots")
    slot_id = None if action == "cancel" else plan["slots"][0]["id"]

    session.discard_offer()
    with pytest.raises(PermissionError, match="Preview and confirm"):
        session.confirm(confirmed=True, slot_id=slot_id)
    assert schedule_snapshot(session.cursor) == before
    assert session.patient_id == original_id
    session.require_verified()
    assert session.preview(action, **answers)["decision"] == plan["decision"]


@pytest.mark.parametrize("reply", ["", "invalid_slot", "no"])
def test_terminal_discards_abandoned_booking(session, monkeypatch, reply):
    from src.main import run_action
    login(session)
    offered = session.preview("book",has_symptoms=False, body_part="knee")["slots"][0]["id"]
    choices = [offered, "no"] if reply == "no" else [reply]
    answers = iter(["knee", "no", "no", *choices])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    run_action(session, "book")
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True, slot_id=offered)
    assert session.patient_id == "pat_008"
    assert session.appointments() == []


def delegation_cases(session):
    session.cursor.execute("""
        SELECT patient_id, queue_id, case_type, summary, status, urgency
        FROM cases WHERE case_type='guardian_delegate'
    """)
    return session.cursor.fetchall()


def test_guardian_sends_delegate_request(session, monkeypatch, capsys):
    from src.main import identify
    answers = iter(["guardian_delegate", "yes",
                    "Ella", "Garcia", "2012-10-10", "202-555-0134",
                    "Ivan", "Ali", "1971-11-04", "202-555-0134"])
    before = schedule_snapshot(session.cursor)

    def answer(prompt):
        if "Type yes to send" in prompt:
            assert not delegation_cases(session)
            return "yes"
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    assert identify(session) is False  # Do not show history or enter the menu.
    assert "sent to the front desk for review" in capsys.readouterr().out
    assert delegation_cases(session) == [dict(
        patient_id="pat_005", queue_id="front_desk", case_type="guardian_delegate",
        summary="Guardian cannot attend. Please review another adult bringing the child.",
        status="open", urgency="routine")]
    assert schedule_snapshot(session.cursor) == before
    with pytest.raises(PermissionError):
        session.confirm(reply="yes")


@pytest.mark.parametrize("reply", ["no", "yes, but wait", "YES", " yes", "yes ", ""])
def test_guardian_reconsiders_request(session, monkeypatch, capsys, reply):
    from src.main import run_action
    session.verify("pat_005", "2012-10-10", "202-555-0134", "pat_034", "1971-11-04")
    answers = iter(["yes", reply])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    run_action(session, "guardian_delegate")
    assert capsys.readouterr().out.strip() == "No request sent."
    with pytest.raises(PermissionError):
        session.confirm(reply="yes")
    assert not delegation_cases(session)


def test_uncle_calling_directly_gets_only_fixed_reply(session, monkeypatch, capsys):
    from src.main import identify
    answers = iter(["guardian_delegate", "no"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(reg, "identify_by_name", lambda *a: pytest.fail("Unexpected lookup"))
    assert identify(session) is False
    assert capsys.readouterr().out.strip() == "A parent or guardian needs to take part. Can one join us now?"
    assert session.patient_id is None
    assert not delegation_cases(session)


def test_unlinked_adult_cannot_send_request(session, monkeypatch, capsys):
    from src.main import identify
    # A known adult who supplies their own details still has to match the child.
    answers = iter(["guardian_delegate", "yes",
                    "Ella", "Garcia", "2012-10-10", "202-555-0134",
                    "Vera", "Shah", "1949-09-20", "202-555-0121"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert identify(session) is False
    output = capsys.readouterr().out
    assert output.endswith("A parent or guardian needs to take part. Can one join us now?\n")
    assert "visit" not in output and "CC-" not in output
    assert not session.patient_id
    assert not delegation_cases(session)


def test_delegate_rechecks_link_and_requires_literal_reply(session):
    session.verify("pat_005", "2012-10-10", "202-555-0134", "pat_034", "1971-11-04")
    session.preview("guardian_delegate")
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)
    session.preview("guardian_delegate")
    session.cursor.execute("UPDATE patients SET guardian_patient_id=NULL WHERE id='pat_005'")
    with pytest.raises(PermissionError, match="A parent or guardian needs to take part"):
        session.confirm(reply="yes")
    assert not delegation_cases(session)


@pytest.mark.parametrize("facts, expected", [
    ({}, "ask"),
    ({"intent": None, "symptoms": None}, "ask"),
    ({"intent": "lookup_patient"}, "unsupported"),
    ({"intent": "unknown", "injury_source": "work"}, "unsupported"),
    ({"intent": "unsupported", "symptoms": ["pain"], "worsening_or_cannot_wait": True}, "unsupported"),
])
def test_invalid_intent_cannot_save_a_case(session, facts, expected):
    login(session)
    session.cursor.execute("SELECT * FROM cases ORDER BY id")
    before = session.cursor.fetchall()
    # A prior real offer must not survive a missing or unsupported request.
    assert session.preview("billing_amount")["decision"] == "case"
    plan = session.preview(**facts)
    assert plan["decision"] == expected
    assert "action" not in plan
    if expected == "ask":
        assert plan["missing_field"] == "intent"
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)
    session.cursor.execute("SELECT * FROM cases ORDER BY id")
    assert session.cursor.fetchall() == before


def test_verified_nulls_and_chart_priority(session):
    from src.rule_engine import Request
    empty = dict.fromkeys(Request.model_fields)
    login(session)
    assert session.preview(**empty)["missing_field"] == "intent"
    assert session.preview(**dict(empty, intent="book", body_part="knee"))["missing_field"] == "has_symptoms"
    assert session.preview(**dict(empty, intent="refill", days_left=1))["missing_field"] == "medicine"
    assert session.preview("cancel", appointment_id=None)["missing_field"] == "existing_appointment_id"
    assert session.preview("records", deadline_stated=None)["missing_field"] == "deadline_stated"
    assert session.preview("referral", deadline_stated=False)["missing_field"] == "is_legal_request"
    with pytest.raises(PermissionError):
        session.confirm(confirmed=True)

    session.verify("pat_009", "1966-04-17", "202-555-0109")
    assert session.preview(**empty)["queue_id"] == "nurse_triage"
    plan = session.preview(**dict(empty, symptoms=[None, "chest_pain"]))
    assert plan["action"] == "emergency_services" and plan["queue_id"] == "nurse_triage"


@pytest.mark.parametrize("part,problem,provider", [
    ("wrist", None, "prov_ben"),
    ("wrist", "fracture", "prov_ram"),
    ("wrist", "wrist_fracture", "prov_ram"),
    ("knee", None, "prov_sam"),
    ("knee", "knee_replacement", "prov_kim"),
    ("knee", "joint_replacement", "prov_kim"),
    ("shoulder", "joint_replacement", "prov_ana"),
])
def test_specialty_through_verified_session(session, part, problem, provider):
    login(session)
    plan = session.preview("book", body_part=part, problem=problem,
                           has_symptoms=False, new_injury=False)
    assert plan["decision"] == "search_slots"
    assert plan["eligible_provider_ids"] == [provider]
    assert all(slot["provider_id"] == provider for slot in plan["slots"])


def test_unclear_problem_cannot_book(session):
    login(session)
    for details in (dict(suspected_problem="fracture"), dict(problem="knee_replacement")):
        plan = session.preview("book", body_part="wrist", new_injury=False, has_symptoms=False, **details)
        if "suspected_problem" in details:
            assert plan["decision"] == "case" and plan["queue_id"] == "front_desk"
        else:
            assert plan["missing_field"] == "problem"
        with pytest.raises(PermissionError):
            session.confirm(confirmed=True)
    with pytest.raises(ValueError):
        session.preview("book", body_part="wrist", problem="prov_sam")


def test_terminal_uncertain_injury_does_not_book(session, monkeypatch, capsys):
    from src.main import run_action
    login(session)
    answers = iter(["ankle", "unsure", "yes", "no", "no", "no"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    run_action(session, "book")
    output = capsys.readouterr().out
    assert "front_desk" in output and "No request sent." in output
    assert not session.appointments()


@pytest.mark.parametrize("part,reason", [("possible wrist fracture", "suspected_fracture"),
                                         ("ankle", "uncertain_injury")])
@pytest.mark.parametrize("reply", ["yes", "no", "YES", " yes", "yes ", "yes, but wait", ""])
def test_review_case_saved_only_on_exact_yes(session, monkeypatch, part, reason, reply):
    from src.main import run_action
    login(session)
    def cases():
        session.cursor.execute("SELECT * FROM cases ORDER BY id")
        return session.cursor.fetchall()

    before = cases()
    schedule = schedule_snapshot(session.cursor)
    answers = iter([part, "unsure", "yes", "no", "no", reply])
    prompts = []

    def answer(prompt):
        prompts.append(prompt)
        if "front desk" in prompt:
            assert cases() == before
        return next(answers)

    monkeypatch.setattr("builtins.input", answer)
    run_action(session, "book")
    assert sum("injury" in prompt.lower() for prompt in prompts) == 1
    assert "front desk" in prompts[-1]
    assert schedule_snapshot(session.cursor) == schedule
    after = cases()
    if reply == "yes":
        assert len(after) == len(before) + 1
        [saved] = [row for row in after if row not in before]
        assert saved["patient_id"] == "pat_008"
        assert saved["case_type"] == reason and saved["queue_id"] == "front_desk"
        assert saved["status"] == "open" and saved["urgency"] == "routine"
        assert saved["provider_id"] is None
    else:
        assert after == before
    with pytest.raises(PermissionError):
        session.confirm(reply="yes")


@pytest.mark.parametrize("details", [
    {"body_part": "wrist", "suspected_problem": "fracture"},
    {"body_part": "ankle", "new_injury": "still_unsure"},
])
@pytest.mark.parametrize("confirmation", [{}, {"confirmed": True}, {"reply": "yes please"}])
def test_review_case_cannot_bypass_exact_reply(session, details, confirmation):
    login(session)
    session.cursor.execute("SELECT count(*) AS total FROM cases")
    before = session.cursor.fetchone()
    plan = session.preview("book", has_symptoms=True, recent_surgery=False,
                           worsening_or_cannot_wait=False, **details)
    assert plan["decision"] == "case"
    plan["requires_exact_yes"] = False
    with pytest.raises(PermissionError):
        session.confirm(**confirmation)
    session.cursor.execute("SELECT count(*) AS total FROM cases")
    assert session.cursor.fetchone() == before


def test_terminal_mild_unsure_injury_shows_slots(session, monkeypatch, capsys):
    from src.main import run_action
    login(session)
    answers = iter(["knee", "unsure", "yes", "no", "no", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    run_action(session, "book")
    output = capsys.readouterr().out
    assert "search_slots" in output and "prov_sam" in output
    assert not session.appointments()


def test_phase4a_handwritten_preview(session):
    import json
    from src.adapter import adapt_turn
    from src.extraction_schema import TurnExtraction
    from src.prompt_builder import build_prompt

    login(session)
    examples = json.loads((ROOT / "tests/turn_examples.json").read_text())
    data = TurnExtraction.model_validate(examples[1])
    prompt = build_prompt("My shoulder hurt last year but it's fine now. My knee hurts today. "
                          "Maybe it's from running. Can I see Dr. Sam?")
    selected = adapt_turn(data, prompt.masked_message, person_ref="caller", request_ref="new_r1")
    assert selected.ask_for is None
    assert session.preview(selected.intent, **selected.answers)["missing_field"] == "recent_surgery"
    assert not session.appointments()
