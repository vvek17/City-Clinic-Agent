"""Start the fictional receptionist with python3 -m src.chat."""
import os
from contextlib import ExitStack

import psycopg
from pydantic import ValidationError

from . import database, identity_flow, registration, replies
from .clinic import Clinic
from .conversation import Conversation
from .main import ask_identity, ask_intake
from .openai_extractor import MODEL, extract_turn


def read_identity(label):
    # Keep names, birthdays and phone numbers out of the AI conversation.
    while True:
        try:
            return ask_identity(label)
        except ValidationError as error:
            print("Please check the fictional details for", *error.errors()[0]["loc"])


def offer_registration(chat, person, guardian):
    # This path is only for a clean no-match. Partial matches go to staff.
    blocked = identity_flow.registration_block(chat, person, guardian)
    if blocked:
        print("Clinic:", blocked)
        return False

    print("Clinic: Welcome to City Clinic!", identity_flow.REGISTER_OFFER)
    if input("Start a new fictional registration? (yes/no): ").strip().lower() != "yes":
        print("Clinic:", identity_flow.NOTHING_SAVED)
        return False
    try:
        print(identity_flow.REGISTER_FORM)
        form = ask_intake(person, guardian)
    except ValidationError as error:
        print("Clinic:", identity_flow.NOTHING_SAVED, "Please check", *error.errors()[0]["loc"])
        return False

    print(identity_flow.REGISTER_REVIEW)
    print(form.model_dump_json(indent=2))
    reply = input("Type yes to save this new patient: ").strip().lower()
    if reply != "yes":
        print("Clinic:", identity_flow.NOTHING_SAVED)
        return False
    try:
        clinic_id = identity_flow.register(chat, form, reply=reply)
    except (PermissionError, ValueError, psycopg.IntegrityError):
        print("Clinic:", identity_flow.REGISTER_FAILED)
        return False
    except psycopg.Error:
        print("Clinic:", replies.SAVE_UNCERTAIN)
        return False

    print("Clinic:", identity_flow.registered(clinic_id))
    print("Clinic:", identity_flow.INSURANCE_PENDING)
    print("Clinic:", chat.resume_after_registration())
    return True


def run_chat(extractor, *, use_langchain=False):
    # One conversation keeps the same memory until the caller exits.
    read_tool = None
    if use_langchain:
        from workflow.clinic_langchain.langchain_extractor import make_read_tool
        from workflow.clinic_langchain.tools import AgentClinic
        clinic = AgentClinic(None)
        read_tool = make_read_tool(clinic)
    else:
        clinic = Clinic(None)
    chat = Conversation(clinic, extractor, read_tool=read_tool)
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
                label = identity_flow.PATIENT_FORM
                if use_langchain:
                    label += " — Please enter your first name, last name, birth date and phone number."
                person = read_identity(label)
                guardian = None
                if identity_flow.age_step(clinic, person) == "minor":
                    guardian = read_identity(identity_flow.GUARDIAN_FORM)

                def connect():
                    if clinic.cursor is None:
                        connection = session.enter_context(database.connect_database())
                        clinic.cursor = session.enter_context(connection.cursor())

                wants_id = "register" in chat.memory.waiting_actions or "lookup" in chat.memory.waiting_actions
                result = identity_flow.submit(chat, person, guardian, connect=connect)
                if use_langchain and result.reply == replies.NOT_FOUND:
                    if not offer_registration(chat, person, guardian):
                        return
                    continue
                print("Clinic:", result.reply)
                if use_langchain and wants_id and not result.ended and clinic.patient_id and not chat.memory.emergency:
                    print("Clinic: Your existing clinic ID is", registration.clinic_id(clinic.patient_id))
                if result.ended:
                    return

            if chat.memory.emergency:
                return


def main(*, use_langchain=False):
    if not os.getenv("OPENAI_API_KEY"):
        print("Run this command in the terminal where you set OPENAI_API_KEY.")
        return
    extractor = extract_turn
    if use_langchain:
        from workflow.clinic_langchain.langchain_extractor import make_extractor
        extractor = make_extractor()
    print("Live chat model:", MODEL)
    try:
        run_chat(extractor, use_langchain=use_langchain)
    except (EOFError, KeyboardInterrupt):
        print("\nChat ended.")
    except psycopg.Error:
        print("Database error. Check the demo database before retrying any change.")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--langchain", action="store_true", help="Use LangChain for fact extraction")
    main(use_langchain=parser.parse_args().langchain)
