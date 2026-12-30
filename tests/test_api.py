"""Web API tests. Demo mode: in-memory seed data and the pretend AI. No OpenAI, no PostgreSQL,
except the parity test, which needs RUN_CLINIC_DB_TESTS=1."""
import json

import pytest
from fastapi.testclient import TestClient

from api import demo_store
from api.main import DEMO_PATIENTS, SAMPLES, create_app
from api.pretend_ai import PretendExtractor
from src import database as db
from src import identity_flow
from src import registration as reg
from src import replies as R
from src.clinic import Clinic
from src.conversation import Conversation
from tests.test_conversation import scratch_database  # noqa: F401  (fixture)

SAMPLE = {s["key"]: s["text"] for s in SAMPLES}


@pytest.fixture
def client():
    return TestClient(create_app())


class Caller:
    def __init__(self, client):
        self.client = client
        self.state = client.post("/api/sessions").json()
        self.id = self.state["session_id"]

    def say(self, text, status=200):
        response = self.client.post(f"/api/sessions/{self.id}/messages", json={"text": text})
        assert response.status_code == status, response.text
        if status == 200:
            self.state = response.json()
        return response.json()

    def identify(self, sample="default", patient=None, guardian=None, status=200):
        body = {"patient": patient or self.client.get(f"/api/demo/patient?sample={sample}").json()}
        if guardian:
            body["guardian"] = guardian
        response = self.client.post(f"/api/sessions/{self.id}/identity", json=body)
        assert response.status_code == status, response.text
        if status == 200:
            self.state = response.json()
        return response.json()

    def answer_until(self, ui, reply="no", limit=8):
        for _ in range(limit):
            if self.state["ui"] == ui:
                return self.state
            assert self.state["ui"] == "yes_no", self.state
            self.say(reply)
        raise AssertionError(f"never reached {ui}: {self.state}")


def stats(client):
    return client.get("/api/demo/stats").json()


def identity_text(sample):
    p = demo_store.Store().patients[DEMO_PATIENTS[sample]]
    return [p["first_name"], p["last_name"], p["date_of_birth"].isoformat(), p["phone"]]


# ----- the seven samples ------------------------------------------------------------
def test_start(client):
    state = Caller(client).state
    assert state["reply"] == R.GREETING and state["ui"] == "text" and not state["emergency"]
    assert client.get("/api/config").json()["label"] == "Demo: made-up data, pretend AI"


def test_full_booking(client):
    before = stats(client)
    caller = Caller(client)
    state = caller.say(SAMPLE["book"])
    assert state["ui"] == "identity_form" and state["reply"] == R.booking_intro("knee")
    assert state["identity_form"]["guardian"] is False
    caller.identify("book")
    assert caller.state["reply"].startswith(R.VERIFIED)
    caller.answer_until("slot_options")
    assert caller.state["reply"].startswith("I found these openings with Dr. Sam")
    options = caller.state["options"]
    assert [o["send"] for o in options] == ["1", "2", "3"] and options[0]["detail"] == "Dr. Sam, North"
    caller.say(options[0]["send"])
    assert caller.state["ui"] == "confirm" and caller.state["proposal"]["kind"] == "slot"
    assert caller.state["reply"].startswith("Nothing is booked yet.")
    assert stats(client) == before   # nothing saved before yes
    caller.say(caller.state["proposal"]["confirm_send"])
    assert caller.state["reply"].startswith("Done. Your appointment is booked for Wednesday, December 23 at 4:00 PM.")
    assert caller.state["ui"] == "text"
    assert stats(client)["booked_appointments"] == before["booked_appointments"] + 1
    # A second "yes" (a double click) books nothing more.
    caller.say("yes")
    assert stats(client)["booked_appointments"] == before["booked_appointments"] + 1


def test_change_shows_the_times_again(client):
    caller = Caller(client)
    caller.say(SAMPLE["book"])
    caller.identify("book")
    caller.answer_until("slot_options")
    caller.say("2")
    caller.say(caller.state["proposal"]["change_send"])
    assert caller.state["reply"].startswith(R.nothing_saved("slot"))
    assert caller.state["ui"] == "slot_options"


def test_cancel(client):
    before = stats(client)
    caller = Caller(client)
    assert caller.say(SAMPLE["cancel"])["ui"] == "identity_form"
    caller.identify("cancel")
    assert caller.state["ui"] == "appointment_options"
    assert caller.state["options"][0]["title"] == "Your shoulder appointment"
    caller.say("1")
    assert caller.state["ui"] == "confirm" and caller.state["proposal"]["kind"] == "cancel"
    caller.say("yes")
    assert caller.state["reply"] == R.cancelled() + " " + R.ANYTHING_ELSE
    assert stats(client)["cancelled_appointments"] == before["cancelled_appointments"] + 1


def test_refill(client):
    before = stats(client)
    caller = Caller(client)
    assert caller.say(SAMPLE["refill"])["reply"] == R.MEDICINE_NAME
    assert caller.say("Levothyroxine")["ui"] == "identity_form"
    caller.identify("refill")
    assert caller.state["reply"] == R.VERIFIED + " How many days of medication do you have left?"
    caller.say("3")
    assert caller.state["ui"] == "confirm" and caller.state["proposal"]["kind"] == "case"
    caller.say("yes")
    assert caller.state["reply"] == R.case_sent("provider_staff") + " " + R.ANYTHING_ELSE
    assert stats(client)["cases"] == before["cases"] + 1


def test_billing(client):
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    caller.identify("billing")
    assert caller.state["reply"] == R.VERIFIED + " " + R.BALANCE
    assert caller.state["ui"] == "confirm"
    caller.say("yes")
    assert caller.state["reply"] == R.case_sent("billing") + " " + R.ANYTHING_ELSE


@pytest.mark.parametrize("key", ["chest", "breath"])
def test_emergency(client, key):
    caller = Caller(client)
    state = caller.say(SAMPLE[key])
    assert state["reply"] == R.EMERGENCY and state["ui"] == "emergency" and state["emergency"]
    # Emergency mode stays on.
    assert caller.say("can I book now?")["reply"] == R.EMERGENCY


def test_chest_pain_never_reaches_the_ai(client):
    state = Caller(client).say(SAMPLE["chest"])
    assert state["debug"]["ai_calls"] == 0


def test_real_person_shows_what_python_says(client):
    # The Conversation does not act on speak_to_staff yet. The API shows its reply unchanged.
    state = Caller(client).say(SAMPLE["person"])
    assert state["reply"] == R.WHAT_DO_YOU_NEED and state["ui"] == "text"
    assert state["debug"]["pretend_ai_extracted"]["conversation_actions"] == ["speak_to_staff"]


def test_crisis(client):
    state = Caller(client).say("I want to end my life")
    assert state["reply"] == R.SELF_HARM and state["ui"] == "crisis" and state["emergency"]


def test_unknown_message_uses_the_normal_fallback(client):
    caller = Caller(client)
    assert caller.say("Tell me a joke")["reply"] == R.FALLBACK
    assert caller.say("Another one")["reply"] == R.MENU


# ----- identity -------------------------------------------------------------------
def test_minor_needs_the_linked_guardian(client):
    store = demo_store.Store()
    ella, ivan = store.patients["pat_005"], store.patients["pat_034"]

    def form(p):
        return {"first_name": p["first_name"], "last_name": p["last_name"],
                "date_of_birth": p["date_of_birth"].isoformat(), "phone": p["phone"]}
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    state = caller.identify(patient=form(ella))
    assert state["ui"] == "identity_form" and state["identity_form"]["guardian"] is True and state["reply"] is None
    state = caller.identify(patient=form(ella), guardian=form(ivan))
    assert state["reply"].startswith(R.VERIFIED)


def test_under_12_ends_the_chat(client):
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    state = caller.identify(patient={"first_name": "Ava", "last_name": "Shah",
                                     "date_of_birth": "2018-04-23", "phone": "202-555-0113"})
    assert state["reply"] == R.UNDER_12 and state["ui"] == "ended"


def test_unknown_patient_is_offered_registration_or_ends(client):
    # A clean no-match now offers registration. Declining still ends the chat with nothing saved.
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    state = caller.identify(patient={"first_name": "Rosa", "last_name": "Lind",
                                     "date_of_birth": "1990-02-02", "phone": "202-555-0199"})
    assert state["reply"] == identity_flow.REGISTER_OFFER and state["ui"] == "register_offer"
    response = client.post(f"/api/sessions/{caller.id}/registration", json={"answer": "no"}).json()
    assert response["reply"] == identity_flow.NOTHING_SAVED and response["ui"] == "ended"


def test_chat_is_closed_while_the_form_is_open(client):
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    assert "private form" in caller.say("Jay Roy", status=409)["error"]


def test_bad_identity_names_fields_but_never_echoes_them(client):
    caller = Caller(client)
    caller.say(SAMPLE["billing"])
    response = client.post(f"/api/sessions/{caller.id}/identity", json={"patient": {
        "first_name": "Jay", "last_name": "Roy", "date_of_birth": "1999-99-99", "phone": "555-867-5309"}})
    assert response.status_code == 422
    error = response.json()["error"]
    assert "birth date" in error and "phone" in error
    assert "1999-99-99" not in error and "867" not in error


def test_identity_never_appears_in_replies_or_debug(client):
    caller = Caller(client)
    caller.say(SAMPLE["book"])
    caller.identify("book")
    seen = [json.dumps(caller.state)]
    for answer in ("no", "no", "no", "1", "yes"):
        seen.append(json.dumps(caller.say(answer)))
    for value in identity_text("book"):
        assert all(value not in text for text in seen)


def test_unknown_session(client):
    response = client.post("/api/sessions/nope/messages", json={"text": "hi"})
    assert response.status_code == 404 and "start over" in response.json()["error"]


def test_one_message_at_a_time(client):
    caller = Caller(client)
    session = client.app.state.sessions.get(caller.id)
    session.lock.acquire()
    try:
        assert "wait" in caller.say("hello", status=409)["error"]
    finally:
        session.lock.release()


# ----- the in-memory store matches PostgreSQL ------------------------------------------
FLOWS = [
    ("book", ["I want to book for my knee", "no", "no", "no", "1", "yes"]),
    ("cancel", ["Cancel my appointment", "1", "yes"]),
    ("refill", ["I need a refill", "Levothyroxine", "3", "yes"]),
    ("billing", ["How much do I owe?", "yes"]),
]


def replay(cursor, sample, messages):
    clinic = Clinic(cursor)
    extractor = PretendExtractor()
    chat = Conversation(clinic, extractor)
    extractor.memory = chat.memory
    p = demo_store.Store().patients[DEMO_PATIENTS[sample]]
    person = reg.Identity(first_name=p["first_name"], last_name=p["last_name"],
                          date_of_birth=p["date_of_birth"], phone=p["phone"])
    out = []
    for message in messages:
        out.append(chat.handle(message))
        if chat.memory.awaiting_identity:
            out.append(chat.submit_identity(person))
    return out


@pytest.mark.parametrize("sample,messages", FLOWS)
def test_demo_store_matches_postgres(scratch_database, sample, messages):  # noqa: F811
    demo_store.install()
    memory = replay(demo_store.Store().cursor(), sample, messages)
    with db.connect_database() as conn, conn.cursor() as cursor:
        with conn.transaction(force_rollback=True):
            real = replay(cursor, sample, messages)
    assert memory == real
    assert memory[-1].startswith("Done.")


def test_reset_restores_the_seed_data(client):
    before = stats(client)
    test_full_booking(client)
    assert stats(client) != before
    assert client.post("/api/demo/reset").json() == before


# ----- new patient registration after a clean no-match ---------------------------------


def new_patient(client):
    return client.get("/api/demo/new-patient").json()


def start_registration(client):
    caller = Caller(client)
    caller.say(SAMPLE["book"])
    demo = new_patient(client)
    caller.identify(patient=demo["identity"])
    assert caller.state["ui"] == "register_offer"
    assert caller.state["reply"] == identity_flow.REGISTER_OFFER
    return caller, demo


def register_step(caller, path="", status=200, **body):
    url = f"/api/sessions/{caller.id}/registration" + path
    response = caller.client.post(url, json=body)
    assert response.status_code == status, response.text
    if status == 200:
        caller.state = response.json()
    return response.json()


def test_new_patient_registers_then_resumes_the_request(client):
    before = stats(client)
    caller, demo = start_registration(client)
    register_step(caller, answer="yes")
    assert caller.state["ui"] == "register_form"
    assert [p["id"] for p in caller.state["register_form"]["plans"]] == ["ins_a", "ins_b", "ins_c", "ins_d", "ins_e", "ins_f"]
    register_step(caller, "/form", **demo["form"])
    assert caller.state["ui"] == "register_review"
    assert stats(client) == before   # nothing saved before yes
    register_step(caller, answer="yes")
    assert caller.state["reply"].startswith("Registration saved. Your clinic ID is CC-")
    assert identity_flow.INSURANCE_PENDING in caller.state["reply"]
    assert caller.state["ui"] == "yes_no" and caller.state["debug"]["verified"]
    assert stats(client)["patients"] == before["patients"] + 1
    # The same details now find the new chart instead of offering registration again.
    again = Caller(client)
    again.say(SAMPLE["book"])
    again.identify(patient=demo["identity"])
    assert again.state["reply"].startswith(R.VERIFIED)


def test_change_details_goes_back_to_the_form(client):
    caller, demo = start_registration(client)
    register_step(caller, answer="yes")
    register_step(caller, "/form", **demo["form"])
    register_step(caller, answer="change")
    assert caller.state["ui"] == "register_form"


@pytest.mark.parametrize("step", ["offer", "form", "review"])
def test_saying_no_saves_nothing(client, step):
    before = stats(client)
    caller, demo = start_registration(client)
    if step != "offer":
        register_step(caller, answer="yes")
    if step == "review":
        register_step(caller, "/form", **demo["form"])
    register_step(caller, answer="no")
    assert caller.state["reply"] == identity_flow.NOTHING_SAVED and caller.state["ui"] == "ended"
    assert stats(client) == before


def test_bad_form_names_fields_without_echoing_them(client):
    caller, demo = start_registration(client)
    register_step(caller, answer="yes")
    bad = dict(demo["form"], email="secret.value@gmail.com", contact_phone="555-9999")
    error = register_step(caller, "/form", status=422, **bad)["error"]
    assert "email" in error and "emergency contact phone" in error
    assert "secret.value" not in error and "555-9999" not in error
    assert client.post(f"/api/sessions/{caller.id}/registration/form", json={"email": "x"}).status_code == 422
    # Still on the form; chat stays closed until the registration ends.
    register_step(caller, "/form", **demo["form"])
    caller.say("hello", status=409)


def test_clinic_refusal_ends_without_saving(client):
    before = stats(client)
    caller, demo = start_registration(client)
    register_step(caller, answer="yes")
    register_step(caller, "/form", **dict(demo["form"], insurance_plan_id="ins_b"))   # member ID is a Plan A number
    register_step(caller, answer="yes")
    assert caller.state["reply"] == identity_flow.REGISTER_FAILED and caller.state["ui"] == "ended"
    assert stats(client) == before


def test_registration_steps_only_when_offered(client):
    caller = Caller(client)
    register_step(caller, status=409, answer="yes")
    register_step(caller, "/form", status=409, **new_patient(client)["form"])
    register_step(caller, status=422, answer="maybe")


def test_partial_match_is_not_offered_registration(client):
    caller = Caller(client)
    caller.say(SAMPLE["book"])
    p = client.get("/api/demo/patient?sample=book").json()
    caller.identify(patient=dict(p, phone="202-555-0199"))
    assert caller.state["ui"] == "ended" and caller.state["reply"] == R.PARTIAL_MATCH


def test_registration_identity_never_returned(client):
    caller, demo = start_registration(client)
    seen = [json.dumps(caller.state)]
    seen.append(json.dumps(register_step(caller, answer="yes")))
    seen.append(json.dumps(register_step(caller, "/form", **demo["form"])))
    seen.append(json.dumps(register_step(caller, answer="yes")))
    for value in demo["identity"].values():
        assert all(value not in text for text in seen)
    session = client.app.state.sessions.get(caller.id)
    assert session._person is None and session._form is None   # forgotten once saved


# ----- the in-memory registration matches PostgreSQL -----------------------------------
def _form(first, dob, phone, plan="ins_a", member="FAKE-A-77777777", guardian=None):
    return reg.Intake(
        identity=reg.Identity(first_name=first, last_name="Fiction", date_of_birth=dob, phone=phone),
        guardian=guardian,
        profile=reg.Profile(phone=phone, email="t@example.com", address="1 Oak Lane, Larkhaven, ZZ 00000",
                            emergency_contact=reg.Contact(name="Rae Fiction", relationship="Sibling",
                                                          phone="202-555-0189"),
                            preferred_language="English", interpreter_required=False,
                            accessibility_needs=[], insurance_plan_id=plan, insurance_id=member),
        primary_body_part="knee", allergies=["Latex"], medicines=["Demo medicine"], medical_history=[])


IVAN = reg.Identity(first_name="Ivan", last_name="Ali", date_of_birth="1971-11-04", phone="202-555-0134")
REGISTRATIONS = [
    _form("Adult", "1990-01-02", "202-555-0198"),
    _form("Adult", "1990-01-02", "202-555-0198", plan="ins_b"),                    # plan does not match
    _form("Young", "2020-04-01", "202-555-0198"),                                  # under 12
    _form("Teen", "2011-02-01", "202-555-0198"),                                   # minor, no guardian
    _form("Teen", "2011-02-01", "202-555-0134", plan="ins_b", member="FAKE-B-77777777", guardian=IVAN),
    _form("Teen", "2011-02-01", "202-555-0134", guardian=IVAN),                    # guardian on another plan
]
SAVED = ("first_name", "date_of_birth", "phone", "email", "address", "insurance_id", "primary_body_part",
         "guardian_patient_id", "guardian_name", "emergency_contact", "preferred_language",
         "interpreter_required", "accessibility_needs", "eligibility_checked_on", "eligibility_status",
         "insurance_plan_id", "allergies", "medicines", "medical_history", "last_visit_date")


def register_outcome(cursor, read_row, form):
    clinic = Clinic(cursor)
    try:
        number = reg.register(clinic, form, confirmed=True)
    except (PermissionError, ValueError) as error:
        return type(error).__name__, str(error)
    row = read_row(reg.database_id(number))
    try:
        reg.register(clinic, form, confirmed=True)
        again = "saved twice"
    except ValueError as error:
        again = str(error)
    return "saved", clinic.patient_id == reg.database_id(number), {k: row[k] for k in SAVED}, again


@pytest.mark.parametrize("form", REGISTRATIONS)
def test_demo_registration_matches_postgres(scratch_database, form):  # noqa: F811
    demo_store.install()
    store = demo_store.Store()
    memory = register_outcome(store.cursor(), lambda pid: store.patients[pid], form)
    with db.connect_database() as conn, conn.cursor() as cursor:
        with conn.transaction(force_rollback=True):
            def read_row(pid):
                cursor.execute("SELECT * FROM patients WHERE id=%s", (pid,))
                return cursor.fetchone()
            real = register_outcome(cursor, read_row, form)
    assert memory == real
