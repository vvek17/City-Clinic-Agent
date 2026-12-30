"""Run the real LangChain pipeline with local responses. No network or API key needed."""
import json
from uuid import uuid4

import pytest

pytest.importorskip("langchain_openai")
import httpx

from src import chat, replies
from src.clinic import Clinic
from src.conversation import Conversation
from src.extraction_schema import TurnExtraction
from workflow.clinic_langchain.langchain_extractor import make_extractor
from src.prompt_builder import build_prompt
from tests.test_conversation import turn


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", uuid4().hex)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    requests = []
    response = {"status": "completed", "answer": turn(conversation_actions=["show_history"]).model_dump_json()}

    def fake_send(client, request, **kwargs):
        requests.append(request)
        if response["status"] == "timeout":
            raise httpx.ReadTimeout("offline timeout", request=request)
        return httpx.Response(200, request=request, json={
            "id": "resp_demo", "object": "response", "created_at": 1,
            "model": "demo", "status": response["status"],
            "output": [{"type": "message", "id": "msg_demo", "role": "assistant",
                        "status": "completed", "content": [{
                            "type": "output_text", "text": response["answer"], "annotations": []
                        }]}],
        })

    monkeypatch.setattr(httpx.Client, "send", fake_send)
    return requests, response


def test_masked_prompt_becomes_validated_facts(offline):
    requests, _ = offline
    prompt = build_prompt("My number is 202-555-0101. When was my last visit?")
    facts = make_extractor()(prompt)
    assert isinstance(facts, TurnExtraction)
    assert facts.conversation_actions == ["show_history"]
    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == "/v1/responses"
    assert request.extensions["timeout"]["read"] == 8
    body = json.loads(request.content)
    assert body["store"] is False
    assert body["text"]["format"]["strict"] is True
    assert [m["role"] for m in body["input"]] == ["developer", "user"]
    assert body["input"][0]["content"] == prompt.developer_message
    assert "202-555-0101" not in str(body)
    assert "[PHONE]" in str(body["input"][1])


@pytest.mark.parametrize("failure", ["timeout", "incomplete", "invalid"])
def test_failures_use_existing_retry_and_fallback(offline, failure):
    requests, response = offline
    if failure == "invalid":
        response["answer"] = "{}"
    else:
        response["status"] = failure
    session = Conversation(Clinic(None), make_extractor())
    assert session.handle("When was my last visit?") == replies.FALLBACK
    assert len(requests) == 2


def test_terminal_checks_safety_first(offline, monkeypatch, capsys):
    requests, _ = offline
    monkeypatch.setattr("builtins.input", lambda _: "I'm having chest pain right now")
    chat.main(use_langchain=True)
    assert replies.EMERGENCY in capsys.readouterr().out
    assert not requests


@pytest.mark.parametrize("status", ["completed", "incomplete", "timeout", "no_call"])
def test_verified_appointment_tool(offline, monkeypatch, status):
    from workflow.clinic_langchain.langchain_extractor import make_appointment_tool

    requests, _ = offline
    clinic = Clinic(None)
    checks = []
    monkeypatch.setattr(clinic, "require_verified", lambda: checks.append("verified"))
    monkeypatch.setattr(clinic, "appointments", lambda: [
        {"body_part": "knee", "starts_at": clinic.now, "id": "private-visit"}
    ])

    def fake_send(client, request, **kwargs):
        requests.append(request)
        if status == "timeout":
            raise httpx.ReadTimeout("offline", request=request)
        return httpx.Response(200, request=request, json={
            "id": "resp_demo", "object": "response", "created_at": 1, "model": "demo",
            "status": "completed" if status == "no_call" else status,
            "output": [] if status == "no_call" else [{
                "type": "function_call", "id": "fc_1", "name": "get_appointments",
                "call_id": "call_1", "arguments": "{}", "status": "completed"
            }]
        })

    monkeypatch.setattr(httpx.Client, "send", fake_send)
    session = Conversation(clinic, lambda prompt: turn(conversation_actions=["list_appointments"]),
                           appointment_tool=make_appointment_tool(clinic))
    assert session.handle("When is my visit? 202-555-0101") == replies.identity_request()
    assert not requests and not checks
    # Simulate successful local verification, then resume the pending action.
    clinic._patient_id = "private-patient"
    session.memory.verified_ref = "caller"
    session.memory.awaiting_identity = None
    reply = session._advance()
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert [t["name"] for t in body["tools"]] == ["get_appointments"]
    assert body["store"] is False
    assert all(value not in str(body) for value in ("202-555-0101", "private-patient", "private-visit"))
    if status == "completed":
        assert checks == ["verified"]
        assert "Your knee appointment" in reply
    else:
        assert not checks
        assert reply == replies.FALLBACK


@pytest.mark.parametrize("calls", [
    [], [{}], [{"name": "cancel_appointment", "args": {}}],
    [{"name": "get_appointments", "args": {"patient_id": "other"}}],
    [{"name": "get_appointments", "args": {}}] * 2,
])
def test_reject_unapproved_requests(calls):
    from workflow.clinic_langchain.tools import execute_tool
    assert execute_tool(Clinic(None), calls) is None


def test_expired_identity_pauses_lookup():
    def expired():
        raise PermissionError

    clinic = Clinic(None)
    clinic._patient_id = "expired"
    session = Conversation(clinic, lambda prompt: turn(conversation_actions=["list_appointments"]),
                           appointment_tool=expired)
    session.memory.verified_ref = "caller"
    assert session.handle("Show my appointments") == replies.identity_request()
    assert session.memory.awaiting_identity == "caller"
    assert session.memory.verified_ref is None
    assert session.memory.waiting_actions == ["list_appointments"]


# Phase 2: real LangChain bindings, with a simulated OpenAI HTTP response.
@pytest.fixture
def read_model(offline, monkeypatch):
    from workflow.clinic_langchain.langchain_extractor import make_read_tool
    from workflow.clinic_langchain.tools import AgentClinic

    requests, _ = offline
    selection = {"name": "get_appointments", "args": {}, "status": "completed"}

    def respond(client, request, **kwargs):
        body = json.loads(request.content)
        requests.append(body)
        if selection["status"] == "timeout":
            raise httpx.ReadTimeout("offline", request=request)
        calls = [{
            "type": "function_call", "id": "fc_1", "call_id": "call_1",
            "status": "completed", "name": selection["name"],
            "arguments": json.dumps(selection["args"]),
        }] if selection["name"] else []
        return httpx.Response(200, request=request, json={
            "id": "resp_demo", "object": "response", "created_at": 1,
            "model": "demo", "status": selection["status"], "output": calls,
        })

    monkeypatch.setattr(httpx.Client, "send", respond)
    clinic = AgentClinic(None)
    session = Conversation(clinic, lambda prompt: turn(), read_tool=make_read_tool(clinic))
    return session, selection, requests


@pytest.mark.parametrize("action", ["lookup", "list_appointments"])
def test_phase2_waits_for_identity(read_model, action):
    session, selection, requests = read_model
    session.extractor = lambda prompt: turn(conversation_actions=[action])
    assert session.handle("Can you check?") == replies.identity_request()
    assert not requests
    assert session.handle("I have chest pain right now") == replies.EMERGENCY
    assert not requests


@pytest.mark.parametrize("name,args,status", [
    ("create_case", {}, "completed"), ("get_insurance", {}, "completed"),
    ("get_appointments", {"patient_id": "other"}, "completed"),
    ("get_appointments", {}, "timeout"), ("get_appointments", {}, "incomplete"),
    (None, {}, "completed"),
])
def test_phase2_rejects_bad_selections_before_read(read_model, monkeypatch, name, args, status):
    session, selection, requests = read_model
    selection.update(name=name, args=args, status=status)
    session.clinic._patient_id = "private-id"
    session.memory.verified_ref = "caller"
    session.extractor = lambda prompt: turn(conversation_actions=["list_appointments"])
    monkeypatch.setattr(session.clinic, "require_verified", lambda: pytest.fail("unexpected lookup"))
    assert session.handle("Show my visits") == replies.READ_FAILED
    assert len(requests) == 1


def test_phase2_database_failure_is_not_an_empty_list(read_model, monkeypatch):
    import psycopg

    session, _, requests = read_model
    session.clinic._patient_id = "private-id"
    session.memory.verified_ref = "caller"
    session.extractor = lambda prompt: turn(conversation_actions=["list_appointments"])

    def unavailable():
        raise psycopg.OperationalError("private database details")

    monkeypatch.setattr(session.clinic, "require_verified", unavailable)
    assert session.handle("Show my visits") == replies.READ_FAILED
    assert len(requests) == 1


def test_phase2_missing_search_plan_cannot_run(read_model):
    from workflow.clinic_langchain.tools import execute_tool

    session, _, _ = read_model
    calls = [{"name": "search_slots", "args": {}}]
    assert execute_tool(session.clinic, calls, action="search_slots") is None


@pytest.fixture(scope="module")
def phase2_database():
    import os
    if os.getenv("RUN_CLINIC_DB_TESTS") != "1":
        pytest.skip("Set RUN_CLINIC_DB_TESTS=1 for the isolated PostgreSQL checks")
    from tests.test_database import temporary_database
    yield from temporary_database()


@pytest.fixture
def verified_agent(phase2_database, read_model):
    from src.database import connect_database

    session, selection, requests = read_model
    with connect_database() as connection, connection.cursor() as cursor:
        with connection.transaction(force_rollback=True):
            session.clinic.cursor = cursor
            session.clinic.verify("pat_008", "2007-07-16", "202-555-0108")
            session.memory.verified_ref = "caller"
            yield session, selection, requests


def test_phase2_four_reads_with_postgres(verified_agent):
    from tests.test_conversation import request

    session, selection, calls = verified_agent
    session.extractor = lambda prompt: turn(conversation_actions=["list_appointments"])
    assert "I don't see any upcoming appointments" in session.handle("Show my appointments")

    selection["name"] = "get_patient_details"
    session.extractor = lambda prompt: turn(conversation_actions=["lookup"])
    assert "I found your chart" in session.handle("Find my chart")

    selection["name"] = "get_insurance"
    message = "Is my insurance in network?"
    session.extractor = lambda prompt: turn(requests=[request("new_r1", "insurance", message)])
    assert "in network" in session.handle(message)

    selection["name"] = "search_slots"
    plan = session.clinic.preview("book", has_symptoms=False, body_part="knee")
    assert plan["decision"] == "search_slots" and plan["slots"]
    assert not session.clinic.appointments()
    assert len(calls) == 4
    for body in calls:
        assert {t["name"] for t in body["tools"]} == {
            "get_patient_details", "get_appointments", "search_slots", "get_insurance"
        }
        assert body["store"] is False
        assert all(secret not in str(body) for secret in ("pat_008", "2007-07-16", "202-555-0108"))

    # The save rechecks eligibility locally without asking the model to approve it.
    session.clinic.confirm(confirmed=True, slot_id=plan["slots"][0]["id"])
    assert len(session.clinic.appointments()) == 1
    assert len(calls) == 4


def test_phase2_rejected_slot_search_clears_offer(verified_agent):
    session, selection, calls = verified_agent
    selection["name"] = "get_patient_details"
    plan = session.clinic.preview("book", has_symptoms=False, body_part="knee")
    assert plan["decision"] == "tool_unavailable"
    with pytest.raises(PermissionError):
        session.clinic.confirm(confirmed=True, slot_id="any")
    assert not session.clinic.appointments()
    assert len(calls) == 1


def test_phase2_post_op_takes_priority(verified_agent):
    session, _, calls = verified_agent
    session.clinic.verify("pat_009", "1966-04-17", "202-555-0109")
    assert session.clinic.preview("book", body_part="back")["queue_id"] == "nurse_triage"
    assert not calls


def test_phase2_only_exact_yes_creates_one_case(verified_agent):
    from tests.test_conversation import request

    session, _, calls = verified_agent
    clinic = session.clinic
    clinic.verify("pat_020", "1959-04-22", "202-555-0120")

    def case_count():
        clinic.cursor.execute("SELECT count(*) AS n FROM cases WHERE patient_id = %s", (clinic.patient_id,))
        return clinic.cursor.fetchone()["n"]

    before = case_count()
    message = "I need a Losartan refill, two days left"
    session.extractor = lambda prompt: turn(requests=[
        request("new_r1", "refill", message, medicine_words="Losartan", days_left=2)
    ])
    session.handle(message)
    assert session.memory.proposal["kind"] == "case"
    assert session.handle("okay") == replies.AGREEMENT_NOT_EXACT
    assert case_count() == before
    session.handle("yes")
    assert case_count() == before + 1
    with pytest.raises(PermissionError):
        clinic.confirm(confirmed=True, reply="yes")
    assert not calls


def test_phase2_terminal_langchain_flow(phase2_database, offline, monkeypatch, capsys):
    """Run the actual LangChain terminal entry point with local model responses."""
    from src.database import connect_database
    from src.registration import Identity

    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT first_name, last_name, date_of_birth, phone FROM patients WHERE id='pat_008'")
        person = Identity(**cursor.fetchone())

    messages = iter(["When is my next appointment?", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(messages))
    monkeypatch.setattr(chat, "read_identity", lambda _: person)
    requests, response = offline
    response["answer"] = turn(conversation_actions=["list_appointments"]).model_dump_json()
    extract = httpx.Client.send

    def simulate(client, request, **kwargs):
        body = json.loads(request.content)
        if not body.get("tools"):
            return extract(client, request, **kwargs)
        requests.append(request)
        assert len(body["tools"]) == 4
        assert all(v not in str(body["input"]) for v in (person.phone, str(person.date_of_birth)))
        return httpx.Response(200, request=request, json={
            "id": "resp_tools", "object": "response", "created_at": 1, "model": "demo",
            "status": "completed", "output": [{
                "type": "function_call", "id": "fc_1", "call_id": "call_1",
                "name": "get_appointments", "arguments": "{}", "status": "completed",
            }],
        })

    monkeypatch.setattr(httpx.Client, "send", simulate)
    chat.main(use_langchain=True)
    output = capsys.readouterr().out
    assert replies.VERIFIED in output
    assert "I don't see any upcoming appointments" in output
    assert len(requests) == 2


def test_phase2_save_failure_never_retries(read_model, monkeypatch):
    import psycopg

    session, _, calls = read_model
    attempts = []

    def disconnect(**kwargs):
        attempts.append(kwargs)
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(session.clinic, "confirm", disconnect)
    session.memory.proposal = {"kind": "case", "intent": "refill"}
    assert session.handle("yes") == replies.SAVE_UNCERTAIN
    assert session.memory.proposal is None
    assert len(attempts) == 1 and not calls
