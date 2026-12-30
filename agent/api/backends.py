"""Where a web session gets its clinic data and its AI.

DemoBackend: made-up data in memory and the pretend AI. Never calls OpenAI. The default.
LiveBackend: the PostgreSQL clinic database and the real OpenAI model, the same pieces the
terminal chat uses (python3 -m src.chat, or with --langchain). Masked chat text goes to OpenAI
and each message costs a little. Confirmed actions change the database.

LangGraph routes messages in live LangChain sessions. Python applies the clinic rules in every mode.
"""
from contextlib import contextmanager

from src import database
from src.clinic import Clinic
from src.conversation import Conversation

from . import demo_store
from .pretend_ai import PretendExtractor

DEMO_LABEL = "Demo: made-up data, pretend AI"
LIVE_LABEL = "Live: real AI and clinic database. Fictional patients only. Each message costs a little"


class Recorder:
    """Wraps a real extractor so the debug panel can show the last extracted facts."""

    def __init__(self, extract):
        self.extract = extract
        self.memory = None
        self.last = None

    def __call__(self, prompt):
        self.last = None
        result = self.extract(prompt)
        self.last = result.model_dump()
        return result


class DemoBackend:
    mode = "demo"
    label = DEMO_LABEL
    conversation_class = Conversation

    def __init__(self, store=None):
        demo_store.install()
        self.store = store or demo_store.Store()

    def new_session_parts(self):
        clinic = Clinic(self.store.cursor())
        return clinic, PretendExtractor(), None

    @contextmanager
    def connected(self, clinic):
        # The store is shared, so changes from different sessions take turns.
        with self.store.lock:
            yield

    def plans(self, clinic):
        return [{"id": k, "name": self.store.plans[k]["name"]} for k in sorted(self.store.plans)]

    def taken(self):
        """Names, member IDs and (birth date, phone) pairs already on file."""
        with self.store.lock:
            people = list(self.store.patients.values())
        return ({(p["first_name"], p["last_name"]) for p in people},
                {p["insurance_id"] for p in people},
                {(p["date_of_birth"].isoformat(), p["phone"]) for p in people})


class LiveBackend:
    mode = "live"
    conversation_class = Conversation

    def __init__(self, *, langchain=False, make_extractor=None, make_read_tool=None, connect=None):
        self.langchain = langchain
        self.label = LIVE_LABEL
        if langchain:
            # Load the optional graph only when the website uses LangChain.
            from workflow.clinic_langgraph.graph import GraphConversation
            self.conversation_class = GraphConversation
            self.label = LIVE_LABEL + " (LangChain + LangGraph)"
        self.connect = connect or database.connect_database
        self.store = None
        # Tests pass make_extractor (a stand-in, no OpenAI). Then the LangChain read tools,
        # which would also call OpenAI, are left out.
        self.offline = make_extractor is not None
        self.offline_read_tool = make_read_tool
        if self.offline:
            self.make_extractor = make_extractor
        elif langchain:
            from workflow.clinic_langchain.langchain_extractor import make_extractor as langchain_extractor
            shared = langchain_extractor()
            self.make_extractor = lambda: Recorder(shared)
        else:
            from src.openai_extractor import extract_turn
            self.make_extractor = lambda: Recorder(extract_turn)

    def new_session_parts(self):
        read_tool = None
        if self.langchain:
            from workflow.clinic_langchain.tools import AgentClinic
            clinic = AgentClinic(None)
            if not self.offline:
                from workflow.clinic_langchain.langchain_extractor import make_read_tool
                read_tool = make_read_tool(clinic)
            elif self.offline_read_tool:
                read_tool = self.offline_read_tool(clinic)
        else:
            clinic = Clinic(None)
        return clinic, self.make_extractor(), read_tool

    @contextmanager
    def connected(self, clinic):
        # One short database connection per request. The clinic keeps who is verified in memory
        # and rechecks it against the database on every request.
        with self.connect() as connection, connection.cursor() as cursor:
            clinic.cursor = cursor
            try:
                yield
            finally:
                clinic.cursor = None

    def plans(self, clinic):
        clinic.cursor.execute("SELECT id, name FROM insurance_plans ORDER BY id")
        return [{"id": row["id"], "name": row["name"]} for row in clinic.cursor.fetchall()]

    def taken(self):
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT first_name, last_name, insurance_id, date_of_birth, phone FROM patients")
            people = cursor.fetchall()
        return ({(p["first_name"], p["last_name"]) for p in people},
                {p["insurance_id"] for p in people},
                {(p["date_of_birth"].isoformat(), p["phone"]) for p in people})
