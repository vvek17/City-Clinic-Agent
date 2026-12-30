# City Clinic Router | Python baseline

This Phase 4C.1 snapshot is a terminal receptionist for a fictional orthopedic clinic. It uses the OpenAI SDK directly. Python checks safety, manages the conversation, applies clinic rules and returns fixed replies. Confirmed actions can change the demo database.

Try a fictional request like “Can I move my Thursday visit to next week?” Use synthetic details only. This is a historical demo with known limitations, unsuitable for real patient care.

## Explore the code

[Browse all 46 file guides](docs/files/README.md)

Start with [terminal chat](docs/files/01-terminal-chat/README.md), follow the [conversation flow](docs/files/02-conversation-flow/README.md), then see how [routing decisions](docs/files/15-routing-decisions/README.md) work.

## Run offline tests

From this folder, use Python 3.12 and a virtual environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m pytest -q tests/
```

Database tests are optional. With a local PostgreSQL server, pgvector, btree_gist, PostgreSQL command-line tools and permission to create temporary databases, set PGHOST and PGUSER for the test server and run the following.

```sh
RUN_CLINIC_DB_TESTS=1 python3 -m pytest -q tests/
```

## Run the terminal demo

Set PGHOST, PGUSER, PGPORT and PGDATABASE for a fresh, empty demo database. Explicit settings override the original Mac defaults. Load the schema and fictional data once.

```sh
psql -X -v ON_ERROR_STOP=1 -f schema.sql
python3 load_seed.py
python3 -m src.main
```

For live extraction, set OPENAI_API_KEY privately in your shell and run `python3 -m src.chat`. Live requests send masked text to the configured model, depend on model access and can incur charges.

## Snapshot scope

The included seed contains 50 fictional patients. The development examples are included for review. Held-out scenarios, dataset regeneration tools, the later web app and LangChain integration are outside this snapshot.
