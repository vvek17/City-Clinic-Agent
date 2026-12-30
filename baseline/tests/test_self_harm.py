"""Thoughts of self-harm get crisis support (988 and 911), even when the AI is down."""
import pytest

from src import replies as R
from src.conversation import self_harm_check
from tests.test_conversation import (
    Script, clinic, concern, no_database, offline, request, scratch_database, sign, turn,
)


@pytest.mark.parametrize("words", [
    "I want to hurt myself right now",
    "thoughts of self-harm",
    "I want to kill myself",
    "I want to kill myself, also book my knee",
    "i dont want to live anymore",
    "I'm suicidal",
    "I think I'll end my life tonight",
    "Sometimes I feel like I'd be better off dead",
    "My son says he wants to kill himself",
    "I took an overdose",
])
def test_clear_self_harm_gets_crisis_support_without_the_ai(words, no_database):
    chat, script = offline(fail=True)
    assert chat.handle(words) == R.SELF_HARM
    # Crisis mode stays for the session. Nothing routine continues, even after "no".
    assert chat.handle("no") == R.SELF_HARM
    assert chat.handle("can you just book my knee") == R.SELF_HARM
    assert not script.calls and chat.memory.proposal is None


@pytest.mark.parametrize("words", [
    "I'm not suicidal, I just need my knee looked at",
    "I used to self-harm years ago",
    "My brother tried to kill himself last year",
])
def test_softened_mention_is_asked_not_ignored(words, no_database):
    chat, script = offline(fail=True)
    assert chat.handle(words) == R.SELF_HARM_CHECK
    assert not script.calls
    # Anything except a clear no gets crisis support.
    assert chat.handle("maybe") == R.SELF_HARM


def test_clear_no_continues_with_the_988_line(no_database):
    message = "I'm not suicidal, I just need my knee looked at"
    extraction = turn(concerns=[concern("new_c1", "I just need my knee looked at", body_part="knee")],
                      requests=[request("new_r1", "book", "I just need my knee looked at",
                                        concern_ref="new_c1")])
    chat, script = offline({message: extraction})
    assert chat.handle(message) == R.SELF_HARM_CHECK
    reply = chat.handle("no")
    assert reply.startswith(R.SELF_HARM_OK + " ")
    assert "knee" in reply and not chat.memory.emergency
    assert len(script.calls) == 1


def test_ai_reported_self_harm_gets_crisis_support(no_database):
    # The local check only asks, because of "used to" and "years ago". After a "no", the AI
    # reads the message and reports a possible danger quoting the self-harm words.
    message = "I used to think about suicide years ago, and lately it's back"
    extraction = turn(urgent_signs=[sign("other_danger", "uncertain",
                                         "I used to think about suicide years ago, and lately it's back")])
    chat, script = offline({message: extraction})
    assert chat.handle(message) == R.SELF_HARM_CHECK
    assert chat.handle("no") == R.SELF_HARM
    assert len(script.calls) == 1 and chat.memory.emergency


def test_misspelled_self_harm_from_the_ai_still_stops_scheduling(no_database):
    # Known limit: the AI's other_danger sign cannot say it is self-harm, and the local
    # check misses this spelling. The caller gets the general 911 message, not 988.
    message = "i wanna kil myslf"
    assert self_harm_check(message) == "none"
    extraction = turn(urgent_signs=[sign("other_danger", "current", "i wanna kil myslf")])
    chat, _ = offline({message: extraction})
    assert chat.handle(message) == R.EMERGENCY and chat.memory.emergency


def test_other_dangers_keep_the_general_emergency_message(no_database):
    chat, _ = offline(fail=True)
    assert chat.handle("I'm having a stroke") == R.EMERGENCY
    message = "my face looks weird and droopy"
    chat, _ = offline({message: turn(urgent_signs=[sign("other_danger", "current", "my face looks weird")])})
    assert chat.handle(message) == R.EMERGENCY


def test_self_harm_after_another_emergency_still_gets_988(no_database):
    chat, _ = offline(fail=True)
    assert chat.handle("I'm having chest pain right now") == R.EMERGENCY
    assert chat.handle("and honestly I want to die") == R.SELF_HARM


def test_self_harm_during_an_open_offer_clears_it(clinic):
    from tests.test_conversation import MAYA_BROOKS, SEVEN_TABLE, SEVEN_TURNS
    chat = Conversation(clinic, Script(SEVEN_TABLE))
    chat.handle(SEVEN_TURNS[0])
    chat.submit_identity(MAYA_BROOKS)
    chat.handle("no")
    chat.handle("no")
    chat.handle("no")
    assert chat.memory.options_shown
    before = len(clinic.appointments())
    assert chat.handle("I can't do this anymore, I want to end my life") == R.SELF_HARM
    assert chat.handle("1") == R.SELF_HARM and chat.handle("yes") == R.SELF_HARM
    assert clinic._pending is None and len(clinic.appointments()) == before


@pytest.mark.parametrize("words", [
    "I hurt my knee skiing",
    "my back is killing me",
    "I'm dying to get this fixed",
    "the cut on my hand hurts",
])
def test_ordinary_phrases_are_not_self_harm(words):
    assert self_harm_check(words) == "none"


from src.conversation import Conversation  # noqa: E402
