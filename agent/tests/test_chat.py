"""Terminal tests with handwritten AI answers and an isolated demo database."""
from src import chat, replies
from tests.test_conversation import ROOT, Script, SEVEN_TABLE, SEVEN_TURNS, scratch_database, no_database


def test_terminal_conversation(scratch_database, monkeypatch, capsys):
    # Maya is one of the optional returning patients. Load her in the scratch DB.
    with chat.database.connect_database() as connection, connection.transaction():
        connection.execute((ROOT / "database/data/returning_demo.sql").read_text())
    answers = iter([SEVEN_TURNS[0], "Maya", "Brooks", "1986-04-12", "202-555-0101",
                    *SEVEN_TURNS[2:]])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    fake = Script(SEVEN_TABLE)
    chat.run_chat(fake)
    output = capsys.readouterr().out
    assert replies.VERIFIED in output
    assert "I found these openings with Dr. Sam" in output
    assert "Nothing is booked yet" in output
    assert replies.EMERGENCY in output
    assert len(fake.calls) == 6
    for prompt in fake.calls:
        assert "Brooks" not in prompt.user_message
        assert "1986-04-12" not in prompt.user_message
        assert "202-555-0101" not in prompt.user_message


def test_emergency_before_database_or_model(no_database, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "I'm having chest pain right now")
    fake = Script()
    chat.run_chat(fake)
    assert replies.EMERGENCY in capsys.readouterr().out
    assert not fake.calls


def test_quit_is_local(no_database, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "quit")
    fake = Script()
    chat.run_chat(fake)
    assert not fake.calls


def test_missing_key(no_database, monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    chat.main()
    assert "OPENAI_API_KEY" in capsys.readouterr().out
