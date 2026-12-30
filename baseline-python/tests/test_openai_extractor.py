"""Exercise the extractor and Conversation offline with a fake OpenAI client."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from openai import APITimeoutError

from src import openai_extractor as extractor
from src import replies
from src.conversation import Conversation
from src.extraction_schema import TurnExtraction
from src.prompt_builder import build_prompt


@pytest.fixture(autouse=True)
def fake_client(monkeypatch):
    # Replace the constructor before calling the extractor, even on a configured machine.
    factory = MagicMock()
    monkeypatch.setattr(extractor, "OpenAI", factory)
    monkeypatch.setenv("OPENAI_API_KEY", uuid4().hex)
    return factory.return_value.__enter__.return_value


@pytest.fixture
def answer():
    return TurnExtraction(
        urgent_signs=[], people=[], concerns=[], surgeries=[], requests=[],
        conversation_actions=["speak_to_staff"], pending_answer="not_answered",
        proposal_reply="none", selected_option=None, corrections=[],
        boundary_flags=[], unclear=[],
    )


def test_completed_answer(fake_client, answer):
    prompt = build_prompt("Can I talk to staff?")
    fake_client.responses.parse.return_value = SimpleNamespace(
        status="completed", output_parsed=answer
    )
    assert extractor.extract_turn(prompt) is answer
    extractor.OpenAI.assert_called_once_with(api_key=os.environ["OPENAI_API_KEY"], max_retries=0)
    fake_client.responses.parse.assert_called_once_with(
        model=extractor.MODEL,
        input=[
            {"role": "developer", "content": prompt.developer_message},
            {"role": "user", "content": prompt.user_message},
        ],
        text_format=TurnExtraction,
        store=False,
        timeout=8.0,
    )


def test_only_masked_message_sent(fake_client, answer):
    prompt = build_prompt("My number is 202-555-0108. I live at 12 Oak St. Can I talk to staff?")
    fake_client.responses.parse.return_value = SimpleNamespace(
        status="completed", output_parsed=answer
    )
    extractor.extract_turn(prompt)
    sent = fake_client.responses.parse.call_args.kwargs
    message = sent["input"][1]["content"]
    assert "[PHONE]" in message and "[ADDRESS]" in message
    assert "Can I talk to staff?" in message
    assert "202-555-0108" not in str(sent)
    assert "12 Oak St" not in str(sent)


@pytest.mark.parametrize("status", ["incomplete", "failed", "completed"])
def test_rejects_unfinished_or_missing_answer(fake_client, answer, status):
    fake_client.responses.parse.return_value = SimpleNamespace(
        status=status, output_parsed=None if status == "completed" else answer
    )
    with pytest.raises(RuntimeError):
        extractor.extract_turn(build_prompt("Can I talk to staff?"))


@pytest.mark.parametrize("failure", ["timeout", "incomplete", "empty"])
def test_conversation_retries_once_then_falls_back(fake_client, failure):
    parse = fake_client.responses.parse
    if failure == "timeout":
        parse.side_effect = APITimeoutError(request=MagicMock())
    else:
        status = "incomplete" if failure == "incomplete" else "completed"
        parse.return_value = SimpleNamespace(status=status, output_parsed=None)

    conversation = Conversation(SimpleNamespace(engine=None), extractor.extract_turn)
    assert conversation.handle("Can I talk to staff?") == replies.FALLBACK
    assert parse.call_count == 2


def test_missing_key_never_creates_client(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        extractor.extract_turn(build_prompt("Can I talk to staff?"))
    extractor.OpenAI.assert_not_called()
