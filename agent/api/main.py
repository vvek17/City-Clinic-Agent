"""FastAPI app for City Clinic Router.

Demo mode (default): made-up data and the pretend AI. Live mode (python3 -m api --live): the
PostgreSQL clinic database and the real OpenAI model. See api/backends.py.

Identity details are accepted only by the identity endpoint, in the request body. They are never
put in URLs, logged, stored in the session or echoed back in errors.
"""
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src import registration as reg
from src import replies as R

from . import demo_store
from .sessions import Busy, NotNow, Sessions

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"
FIELD_NAMES = {"first_name": "first name", "last_name": "last name",
               "date_of_birth": "birth date (YYYY-MM-DD)", "phone": "phone (202-555-01xx)"}

# Seed patients that work for each sample. Chosen and checked in Python, not in the browser.
DEMO_PATIENTS = {"book": "pat_008", "cancel": "pat_013", "refill": "pat_012", "billing": "pat_010",
                 "default": "pat_008"}
SAMPLES = [
    {"key": "book", "text": "I want to book for my knee"},
    {"key": "cancel", "text": "Cancel my appointment"},
    {"key": "refill", "text": "I need a refill"},
    {"key": "billing", "text": "How much do I owe?"},
    {"key": "chest", "text": "I have chest pain"},
    {"key": "breath", "text": "I can't catch my breath"},
    {"key": "person", "text": "I want to talk to a real person"},
]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1000)


class RegistrationAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Literal["yes", "no", "change"]


Text = Field(max_length=200)


class NewPatient(BaseModel):
    """The new patient form. Name, birth date and phone are not here: they came with the identity form."""
    model_config = ConfigDict(extra="forbid")
    email: str = Text
    street: str = Text
    contact_name: str = Text
    contact_relationship: str = Text
    contact_phone: str = Text
    preferred_language: str = Text
    interpreter_required: bool
    accessibility_needs: str = Field("", max_length=200)
    insurance_plan_id: str = Text
    insurance_id: str = Text
    primary_body_part: str = Text
    allergies: str = Field("", max_length=200)
    medicines: str = Field("", max_length=200)
    medical_history: str = Field("", max_length=200)


# Readable names for the new patient form. Errors name the field and never echo the value.
FORM_FIELDS = {
    "email": "email (name@example.com)", "street": "street address",
    "contact_name": "emergency contact name", "contact_relationship": "emergency contact relationship",
    "contact_phone": "emergency contact phone (202-555-01xx)", "preferred_language": "preferred language",
    "interpreter_required": "interpreter answer", "accessibility_needs": "accessibility needs",
    "insurance_plan_id": "insurance plan", "insurance_id": "member ID (FAKE-A-12345678)",
    "primary_body_part": "body part", "allergies": "allergies", "medicines": "medicines",
    "medical_history": "medical history",
    "profile.email": "email (name@example.com)", "profile.address": "street address",
    "profile.emergency_contact.name": "emergency contact name",
    "profile.emergency_contact.relationship": "emergency contact relationship",
    "profile.emergency_contact.phone": "emergency contact phone (202-555-01xx)",
    "profile.preferred_language": "preferred language",
    "profile.insurance_plan_id": "insurance plan", "profile.insurance_id": "member ID (FAKE-A-12345678)",
}
NEW_DEMO_PEOPLE = [("Nora", "Vale"), ("Owen", "Pike"), ("Tess", "Lund"), ("Milo", "Hart"),
                   ("Ines", "Cole"), ("Ruth", "Bell"), ("Theo", "Marsh"), ("Lena", "Frost")]


def _which(error, names):
    which = []
    for item in error.errors():
        path = ".".join(str(part) for part in item["loc"] if not isinstance(part, int))
        name = names.get(path) or names.get(path.split(".")[-1], "the details")
        if name not in which:
            which.append(name)
    return "Please check the " + ", ".join(which) + "."


def create_app(sessions: Optional[Sessions] = None) -> FastAPI:
    app = FastAPI(title="City Clinic Router", docs_url=None, redoc_url=None)
    app.state.sessions = sessions or Sessions()
    backend = app.state.sessions.backend
    seed = {}

    def seed_store():
        # Fictional seed patients for the fill buttons. In live mode this reads data/seed.json only.
        if "store" not in seed:
            seed["store"] = app.state.sessions.store or demo_store.Store()
        return seed["store"]

    def demo_only():
        if backend.mode != "demo":
            raise HTTPException(404, "Only available in demo mode.")

    def find(session_id):
        session = app.state.sessions.get(session_id)
        if not session:
            raise HTTPException(404, "This chat has expired. Please start over.")
        return session

    def run(session, action):
        try:
            return app.state.sessions.run(session, action)
        except Busy:
            raise HTTPException(409, "Please wait for the last reply.") from None

    @app.get("/api/config")
    def config():
        return {"mode": backend.mode, "label": backend.label, "samples": SAMPLES}

    @app.post("/api/sessions")
    def start():
        session = app.state.sessions.create()
        return session.state(R.GREETING)

    @app.post("/api/sessions/{session_id}/messages")
    def message(session_id: str, body: Message):
        session = find(session_id)
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "Please type a message.")

        def act():
            if session.ui() == "identity_form":
                raise HTTPException(409, "Please fill in the private form first.")
            if session.registration:
                raise HTTPException(409, "Please finish or cancel the registration first.")
            return session.state(session.handle(text))
        return run(session, act)

    @app.post("/api/sessions/{session_id}/identity")
    async def identity(session_id: str, request: Request):
        session = find(session_id)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(422, "Please fill in every field.") from None
        if not isinstance(body, dict) or not isinstance(body.get("patient"), dict):
            raise HTTPException(422, "Please fill in every field.")
        try:
            person = reg.Identity.model_validate(body["patient"])
            guardian = body.get("guardian")
            guardian = reg.Identity.model_validate(guardian) if isinstance(guardian, dict) else None
        except ValidationError as error:
            # Name the fields only. Never echo what was typed.
            which = []
            for item in error.errors():
                name = FIELD_NAMES.get(str(item["loc"][-1]) if item["loc"] else "", "the details")
                if name not in which:
                    which.append(name)
            raise HTTPException(422, "Please check the " + ", ".join(which) + ".") from None

        def act():
            if session.ui() != "identity_form":
                raise HTTPException(409, "No details are needed right now.")
            return session.state(session.submit_identity(person, guardian))
        return run(session, act)

    @app.post("/api/sessions/{session_id}/registration")
    def registration(session_id: str, body: RegistrationAnswer):
        session = find(session_id)

        def act():
            try:
                return session.state(session.registration_answer(body.answer))
            except NotNow:
                raise HTTPException(409, "That step is not available right now.") from None
        return run(session, act)

    @app.post("/api/sessions/{session_id}/registration/form")
    async def registration_form(session_id: str, request: Request):
        session = find(session_id)
        try:
            body = await request.json()
            fields = NewPatient.model_validate(body).model_dump()
        except ValidationError as error:
            raise HTTPException(422, _which(error, FORM_FIELDS)) from None
        except ValueError:
            raise HTTPException(422, "Please fill in every field.") from None

        def act():
            try:
                return session.state(session.registration_form(fields))
            except NotNow:
                raise HTTPException(409, "That step is not available right now.") from None
            except ValidationError as error:
                raise HTTPException(422, _which(error, FORM_FIELDS)) from None
        return run(session, act)

    @app.get("/api/demo/patient")
    def demo_patient(sample: str = "default"):
        # Fictional seed patient for the "Fill demo patient" button.
        p = seed_store().patients[DEMO_PATIENTS.get(sample, DEMO_PATIENTS["default"])]
        return {"first_name": p["first_name"], "last_name": p["last_name"],
                "date_of_birth": p["date_of_birth"].isoformat(), "phone": p["phone"]}

    @app.get("/api/demo/new-patient")
    def demo_new_patient():
        # A made-up person who is not on file yet, plus made-up form answers, for trying registration.
        names, used_ids, pairs = backend.taken()
        first, last = next((n for n in NEW_DEMO_PEOPLE if n not in names), NEW_DEMO_PEOPLE[0])
        dob = "1988-03-14"
        phone = next((f"202-555-01{n:02d}" for n in range(90, 100) if (dob, f"202-555-01{n:02d}") not in pairs),
                     "202-555-0190")
        member = next(f"FAKE-A-{n:08d}" for n in range(40000000, 40001000) if f"FAKE-A-{n:08d}" not in used_ids)
        return {"identity": {"first_name": first, "last_name": last, "date_of_birth": dob, "phone": phone},
                "form": {"email": f"{first}.{last}@example.com".lower(), "street": "12 Elm Street",
                         "contact_name": "Rae " + last, "contact_relationship": "Sibling",
                         "contact_phone": "202-555-0189", "preferred_language": "English",
                         "interpreter_required": False, "accessibility_needs": "",
                         "insurance_plan_id": "ins_a", "insurance_id": member, "primary_body_part": "knee",
                         "allergies": "", "medicines": "", "medical_history": ""}}

    @app.get("/api/demo/stats")
    def demo_stats():
        # Counts only, so tests can check that one click books once.
        demo_only()
        store = app.state.sessions.store
        with store.lock:
            return {"patients": len(store.patients),
                    "booked_appointments": sum(a["status"] == "booked" for a in store.appointments),
                    "cancelled_appointments": sum(a["status"] == "cancelled" for a in store.appointments),
                    "cases": len(store.cases)}

    @app.post("/api/demo/reset")
    def demo_reset():
        # Demo only: put the made-up data back as it was when the server started.
        demo_only()
        app.state.sessions.store.reset()
        return demo_stats()

    @app.exception_handler(HTTPException)
    def http_error(request, exc):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(psycopg.Error)
    def database_error(request, exc):
        return JSONResponse({"error": "Database error. Check the clinic database before retrying any change."},
                            status_code=503)

    @app.exception_handler(Exception)
    def server_error(request, exc):
        return JSONResponse({"error": "Something went wrong. Please start over."},
                            status_code=500)

    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str):
            target = DIST / path
            if path and target.is_file() and DIST in target.resolve().parents:
                return FileResponse(target)
            return FileResponse(DIST / "index.html")

    return app


app = create_app()
