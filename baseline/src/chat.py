"""Start the fictional receptionist with python3 -m src.chat."""
import os
from contextlib import ExitStack

import psycopg
from pydantic import ValidationError

from . import database, registration, replies
from .clinic import Clinic
from .conversation import Conversation
from .main import ask_identity
from .openai_extractor import MODEL, extract_turn


def read_identity(label):
    # Keep names, birthdays and phone numbers out of the AI conversation.
    while True:
        try:
            return ask_identity(label)
        except ValidationError as error:
            print("Please check the fictional details for", *error.errors()[0]["loc"])


def run_chat(extractor):
    # One conversation keeps the same memory until the caller exits.
    clinic = Clinic(None)
    chat = Conversation(clinic, extractor)
    print("City Clinic | Fictional patients only |", clinic.now)
    print("Masked chat messages go to OpenAI and may cost money.")
    print("Confirmed actions change the demo database. Type quit or press Ctrl+C to stop.")

    # Wait until verification to connect. Emergency replies can work without PostgreSQL.
    with ExitStack() as session:
        while True:
            message = input("You: ").strip()
            if message.lower() in ("quit", "exit"):
                return
            if not message:
                continue
            print("Clinic:", chat.handle(message))

            while chat.memory.awaiting_identity and not chat.memory.emergency:
                person = read_identity("Patient details (local only)")
                age = registration.age_policy(clinic, person)["decision"]
                if age not in ("adult", "minor"):
                    print("Clinic:", replies.UNDER_12)
                    return
                guardian = None
                if age == "minor":
                    guardian = read_identity("Linked guardian details (local only)")

                if clinic.cursor is None:
                    connection = session.enter_context(database.connect_database())
                    clinic.cursor = session.enter_context(connection.cursor())

                reply = chat.submit_identity(person, guardian)
                print("Clinic:", reply)
                if reply in (replies.NOT_FOUND, replies.PARTIAL_MATCH, replies.GUARDIAN_NEEDED):
                    return

            if chat.memory.emergency:
                return


def main():
    if not os.getenv("OPENAI_API_KEY"):
        print("Run this command in the terminal where you set OPENAI_API_KEY.")
        return
    print("Live chat model:", MODEL)
    try:
        run_chat(extract_turn)
    except (EOFError, KeyboardInterrupt):
        print("\nChat ended.")
    except psycopg.Error:
        print("Database error. Check the demo database before retrying any change.")


if __name__ == "__main__":
    main()
