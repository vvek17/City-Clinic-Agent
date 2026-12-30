"""Live website mode on a temporary PostgreSQL database. The pretend AI stands in for OpenAI,
so these tests make no paid calls. Needs RUN_CLINIC_DB_TESTS=1."""
import pytest
from fastapi.testclient import TestClient

from api.backends import LiveBackend
from api.main import create_app
from api.pretend_ai import PretendExtractor
from api.sessions import Sessions
from src import database as db
from src import identity_flow
from src import replies as R
from tests.test_api import Caller, register_step
from tests.test_conversation import scratch_database  # noqa: F401  (fixture)


def live_client(langchain=False):
    backend = LiveBackend(langchain=langchain, make_extractor=PretendExtractor)
    return TestClient(create_app(Sessions(backend=backend)))


def count(table, where="true"):
    with db.connect_database() as conn, conn.cursor() as cursor:
        cursor.execute(f"SELECT count(*) AS n FROM {table} WHERE {where}")
        return cursor.fetchone()["n"]


@pytest.mark.parametrize("langchain", [False, True])
def test_live_booking_saves_to_postgres(scratch_database, langchain):  # noqa: F811
    client = live_client(langchain)
    config = client.get("/api/config").json()
    assert config["mode"] == "live" and "Live" in config["label"]
    before = count("appointments", "status='booked'")
    caller = Caller(client)
    caller.say("I want to book for my knee")
    caller.identify("book")
    assert caller.state["reply"].startswith(R.VERIFIED)
    for answer in ("no", "no", "no"):
        caller.say(answer)
    assert caller.state["ui"] == "slot_options"
    caller.say("1")
    assert count("appointments", "status='booked'") == before   # nothing saved before yes
    caller.say("yes")
    assert caller.state["reply"].startswith("Done.")
    assert count("appointments", "status='booked'") == before + 1
    # The connection is closed between requests.
    session = client.app.state.sessions.get(caller.id)
    assert session.clinic.cursor is None
    # Cancel it again through the website, so the next case starts from the same charts.
    again = Caller(client)
    again.say("Cancel my appointment")
    again.identify("book")
    again.say("1")
    again.say("yes")
    assert count("appointments", "status='booked'") == before


def test_live_registration_saves_to_postgres(scratch_database):  # noqa: F811
    client = live_client()
    before = count("patients")
    caller = Caller(client)
    caller.say("my left shoulder hurts")
    demo = client.get("/api/demo/new-patient").json()
    caller.identify(patient=demo["identity"])
    assert caller.state["ui"] == "register_offer"
    register_step(caller, answer="yes")
    assert [p["id"] for p in caller.state["register_form"]["plans"]][0] == "ins_a"
    register_step(caller, "/form", **demo["form"])
    assert count("patients") == before
    register_step(caller, answer="yes")
    assert caller.state["reply"].startswith("Registration saved. Your clinic ID is CC-")
    assert count("patients") == before + 1
    # The filler now picks someone else, because this person is on file.
    assert client.get("/api/demo/new-patient").json()["identity"] != demo["identity"]


def test_demo_only_endpoints_are_off_in_live_mode(scratch_database):  # noqa: F811
    client = live_client()
    assert client.get("/api/demo/stats").status_code == 404
    assert client.post("/api/demo/reset").status_code == 404
    assert client.get("/api/demo/patient?sample=book").status_code == 200   # fictional seed values


def test_database_down_gives_a_plain_message():
    def broken():
        import psycopg
        raise psycopg.OperationalError("down")
    backend = LiveBackend(make_extractor=PretendExtractor, connect=broken)
    client = TestClient(create_app(Sessions(backend=backend)), raise_server_exceptions=False)
    caller = Caller(client)
    response = client.post(f"/api/sessions/{caller.id}/messages", json={"text": "hello"})
    assert response.status_code == 503 and "Database error" in response.json()["error"]


# ----- the pretend AI understands everyday wording ----------------------------------
@pytest.mark.parametrize("text,ui,start", [
    ("I amhaving pain shoulder", "identity_form", "I can help with an appointment for your shoulder."),
    ("my left knee hurts", "identity_form", "I can help with an appointment for your knee."),
    ("my lower back is killing me", "identity_form", "I can help with an appointment for your back."),
    ("can you cancel my appt", "identity_form", "I can help with that."),
    ("my chest feels tight", "emergency", "This could be an emergency."),
    ("call me back please", "text", R.FALLBACK[:20]),
    ("asdf", "text", R.FALLBACK[:20]),
])
def test_pretend_ai_everyday_wording(text, ui, start):
    client = TestClient(create_app())
    caller = Caller(client)
    caller.say(text)
    assert caller.state["ui"] == ui and caller.state["reply"].startswith(start)


def test_word_matcher_does_not_steal_answers():
    # While the clinic waits for a medicine name, "knee" is a medicine answer, not a new booking.
    client = TestClient(create_app())
    caller = Caller(client)
    caller.say("I need a refill")
    assert caller.state["debug"]["pending_question"]["field"] == "medicine"
    caller.say("my knee pills")
    assert caller.state["ui"] != "identity_form" or "knee" not in caller.state["reply"]


def test_registration_offer_text_is_shared():
    assert identity_flow.REGISTER_OFFER.startswith("I couldn't find a matching chart")


# ----- LangChain flow: reason first, then identity, then registration if not on file ----------
from workflow.clinic_langchain.tools import ALLOWED_TOOL, execute_tool  # noqa: E402
from api.pretend_ai import _concern, _turn  # noqa: E402

STORY = "I am having problem in shoulder"


class StoryExtractor(PretendExtractor):
    """Like the real model: a problem described without a request is a concern only."""

    def _extract(self, text):
        if text.strip() == STORY:
            return _turn(concerns=[_concern("new_c1", STORY, body_part="shoulder")])
        return super()._extract(text)


def model_free_read_tool(clinic):
    # The model's tool choice is replaced by the one Python allows; the real tool code still runs.
    def read(action, *, slot_search=None):
        request = [{"name": ALLOWED_TOOL[action], "args": {}}]
        return execute_tool(clinic, request, action=action, slot_search=slot_search)
    return read


def langchain_client():
    backend = LiveBackend(langchain=True, make_extractor=StoryExtractor, make_read_tool=model_free_read_tool)
    return TestClient(create_app(Sessions(backend=backend)))


def test_langchain_reason_then_identity_for_known_patient(scratch_database):  # noqa: F811
    client = langchain_client()
    caller = Caller(client)
    assert caller.state["reply"] == R.GREETING
    caller.say(STORY)
    assert caller.state["ui"] == "identity_form"
    caller.identify("book")
    assert caller.state["reply"] == R.VERIFIED + " Would you like to be seen for your shoulder?"
    caller.say("yes")
    assert caller.state["ui"] == "yes_no"   # the routine booking questions follow


def test_langchain_reason_then_registration_for_new_patient(scratch_database):  # noqa: F811
    client = langchain_client()
    before = count("patients")
    caller = Caller(client)
    caller.say(STORY)
    demo = client.get("/api/demo/new-patient").json()
    caller.identify(patient=demo["identity"])
    assert caller.state["ui"] == "register_offer"
    register_step(caller, answer="yes")
    register_step(caller, "/form", **dict(demo["form"], primary_body_part="shoulder"))
    register_step(caller, answer="yes")
    reply = caller.state["reply"]
    assert reply.startswith("Registration saved. Your clinic ID is CC-")
    assert reply.endswith("Would you like to be seen for your shoulder?")
    assert count("patients") == before + 1
