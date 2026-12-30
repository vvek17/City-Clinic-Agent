# City Clinic Agent

A fictional orthopedic receptionist with a React chat interface and a Python backend. Callers can describe a problem, look up appointments, register, and confirm scheduling changes. The demo uses 50 fictional patients.

## From Python to LangChain and LangGraph

The [original Python version](../baseline/) keeps the first implementation available for comparison. The current app shares its clinic rules across the terminal and website.

| Step | What happens | Code |
| --- | --- | --- |
| Receive a message | The website sends it to FastAPI. Each session has its own conversation. | [React](web/src/App.tsx) · [Sessions](api/sessions.py) |
| Choose the next step | LangGraph runs safety checks first. It can stop immediately, handle a pending answer, or continue to extraction. | [Graph](workflow/clinic_langgraph/graph.py) · [Route diagram](workflow/clinic_langgraph/README.md) |
| Understand the caller | Python masks sensitive details. LangChain asks OpenAI for structured facts and the app checks supporting quotes. | [Extractor](workflow/clinic_langchain/langchain_extractor.py) · [Schema](src/extraction_schema.py) |
| Apply clinic policy | Python checks identity, asks for missing details, and decides which actions are allowed. | [Conversation](src/conversation.py) · [Rules](src/rule_engine.py) |
| Read or save | Python checks tool requests for appointments, patient details, insurance, and available slots. Registration and scheduling changes require confirmation. | [Tools](workflow/clinic_langchain/tools.py) · [Clinic](src/clinic.py) |
| Reply | Python selects fixed wording. Session memory carries the conversation forward. | [Replies](src/replies.py) · [Memory](src/memory.py) |

For example, “My shoulder hurts” describes a concern. The agent can verify the caller and ask whether they want an appointment. Describing pain alone never authorizes a booking.

## Try the website locally

Use Python 3.12, Node.js and npm. Run these commands from the repository root after cloning.

```sh
cd agent
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m api
```

Open http://127.0.0.1:8000. This mode uses simulated extraction and an in-memory copy of the demo data. It needs no API key. The server builds the frontend on first use.

## Run the live agent

Live mode makes paid API calls and can change the demo database. Use fictional details only. Install Docker Compose and the PostgreSQL client tools. Start a fresh demo database, wait for PostgreSQL to be ready, then load the seed once.

```sh
docker compose up -d db
export PGHOST=127.0.0.1 PGPORT=5432 PGUSER=clinic PGDATABASE=city_clinic
export PGPASSWORD=clinic_local_only
python3 database/load_seed.py
```

The password above is the local Docker demo default. Keep the OpenAI key in your shell. In macOS zsh, run these lines individually.

```zsh
read -s "OPENAI_API_KEY?Enter API key: "
export OPENAI_API_KEY
python3 -m api --live --langchain
```

Open Debug to see the graph steps for the last message. The terminal uses LangChain with the Python conversation loop. Run `python3 -m src.chat --langchain` instead. The [terminal](src/chat.py) and [web backend](api/backends.py) both support the direct OpenAI path when the LangChain flag is omitted in live mode.

## Tests and limits

Run `python3 -m pytest -q tests/` for the Python suite. To include database tests, use `RUN_CLINIC_DB_TESTS=1 python3 -m pytest -q tests/` with a PostgreSQL account allowed to create temporary databases.

This is a portfolio demo. Earlier evaluation missed some urgent messages. Masking may also miss identifying details. Transfers are simulated. Do not use real patient data or rely on the demo for medical care.

[Agent concepts](docs/agentic-ai-core/README.md) · [Change history](CHANGELOG.md) · [Design decisions](docs/DECISIONS.md) · [Database schema](database/schema.sql)
