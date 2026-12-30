# City Clinic Router change history

Add the newest change at the top of **Unreleased**. Copy the [entry template](docs/CHANGE_TEMPLATE.md) for each change. Keep clinic policy decisions in [DECISIONS.md](docs/DECISIONS.md) and link to them when relevant.

## Unreleased

### 2026-12-30 — Connected LangGraph to the live website

- `python3 -m api --live --langchain` uses the terminal's graph for each browser session. The site label identifies this mode and Debug lists the last message's node names. Demo and direct OpenAI sessions keep their original workflow.
- No tests or API calls were run for this change.

### 2026-12-30 — Connected LangGraph to terminal chat

- `python3 -m src.chat --langchain` routes messages through [GraphConversation](workflow/clinic_langgraph/graph.py) using the existing LangChain extractor and tools. The default terminal command and website are unchanged.
- Added LangGraph to the optional dependencies. No tests or API calls were run.

### 2026-12-30 — Grouped LangChain and LangGraph under `workflow/`

- [LangChain](workflow/clinic_langchain/) contains the extractor and tools. [LangGraph](workflow/clinic_langgraph/graph.py) contains the existing workflow and turn state. Updated imports for the terminal, web backend and tests.
- No tests or API calls ran for this folder change.

### 2026-12-29 — Website greeting asks for the reason; LangChain web flow tested

- **Change** A new website chat opens with "How can I help you today? Please tell me the reason for your visit." With `python3 -m api --live --langchain`, a reason alone leads to safety checks, the details form, registration if not on file, then "Would you like to be seen for ...?".
- **Checks** 533 Python tests passed, including both LangChain web flows on a temporary database. The model's tool choice was replaced by the allowed choice; the real tool code ran. 16 Playwright tests passed. No OpenAI calls.
- **Still open** Without `--langchain`, a reason alone still gets "What can I help you with today?" (Gap 7, kept on purpose).

### 2026-12-29 — Live mode for the website

- **Change** `python3 -m api --live` serves the website on the real OpenAI model and the PostgreSQL clinic database; add `--langchain` for the LangChain extractor and read tools. Plain `python3 -m api` is still the offline demo. The demo's pretend AI now also understands simple everyday wording.
- **Why** The website could only run on made-up data with the pretend AI.
- **Files** [backends.py](api/backends.py) (demo and live data sources), [sessions.py](api/sessions.py), [main.py](api/main.py), [\_\_main\_\_.py](api/__main__.py), [pretend_ai.py](api/pretend_ai.py), [live tests](tests/test_api_live.py).
- **Checks** 531 Python tests passed with temporary PostgreSQL, including live-mode booking (direct and LangChain clinic) and registration on a temporary database with the pretend AI in place of OpenAI. 16 Playwright tests passed. No OpenAI calls were made.
- **Still open** Live mode has not been run with a real key. Real-model accuracy on the website is unmeasured.

### 2026-12-29 — Ask for identity at the start of routine LangChain chats

- Greetings and symptom stories now lead to the local patient form after safety checks. The same verified patient can continue without repeating the form. A symptom alone still needs an explicit booking request or agreement.
- A clean no-match receives a welcome and a registration offer. The form requires confirmation before saving. No tests or model calls were run for this change.

### 2026-12-29 — Web demo: new patient registration and chat-style layout

- **Change** When the identity form finds no chart, the website offers registration: offer, new patient form, review, then Save. Nothing is saved before Save. Afterwards the original request continues. The page now uses a chat-app layout: sidebar, centered conversation, rounded message box.
- **Why** The LangChain terminal could register new patients but the website could not.
- **Files** [identity_flow.py](src/identity_flow.py) now holds the shared registration check and wording; [chat.py](src/chat.py) uses it with the same terminal behavior. [demo_store.py](api/demo_store.py) mirrors `registration.register` in memory. New endpoints in [main.py](api/main.py) and steps in [sessions.py](api/sessions.py). Page: [App.tsx](web/src/App.tsx), [RegistrationPanel.tsx](web/src/RegistrationPanel.tsx), [IdentityPanel.tsx](web/src/IdentityPanel.tsx), [ui.tsx](web/src/ui.tsx).
- **Checks** 517 Python tests passed with temporary PostgreSQL, including 6 cases comparing in-memory and PostgreSQL registration. 18 Playwright tests passed on desktop and phone. One web test changed on purpose: an unknown patient is now offered registration instead of the chat ending. No OpenAI calls.
- **Still open** The website remains demo mode only (in-memory data, pretend AI). It does not use LangChain or the real database. A registration refused by the clinic (for example a member ID that does not match the plan) ends the chat, as in the terminal.

### 2026-12-29 — Added local registration to LangChain terminal chat

- Python runs `lookup_patient` and `register_patient` locally. The model cannot invoke either tool or supply confirmation. An existing verified chart keeps its ID. Possible matches go to staff.
- A new patient can review the fictional intake form and type yes to save. Registration rechecks duplicates, returns a reusable clinic ID and leaves insurance pending. The terminal then resumes the request.
- No tests or paid API calls were run for this change.

### 2026-12-29 — Connected and tested four LangChain read tools

- LangChain terminal chat can request appointment lists, a limited chart summary, insurance status and available slots. Python checks the selected tool against the verified task and keeps search filters and chart data local. Each live selection adds a model call.
- Failed lookups use a fixed reply. The model cannot create cases. Python requires an explicit yes and avoids retrying an uncertain save.
- The Phase 2 LangChain suite passed 31 tests in 1.00s using simulated model responses and temporary PostgreSQL. This run did not measure live model accuracy or run the baseline suite.

### 2026-12-29 — Added four local clinic tools for LangChain chat

- Python runs patient details, insurance, slot search and confirmed staff case tools in [workflow/clinic_langchain/tools.py](workflow/clinic_langchain/tools.py). The model can request appointment lookup only. The other tools reuse the clinic workflow without additional model calls.
- No tests run for this change.

### 2026-12-29 — Connected the read-only appointment tool

- **Change** After identity verification, LangChain terminal chat can request the caller's upcoming appointments. Python checks the tool name and arguments, rechecks verification and formats the result locally.
- **Cost** Live tool selection adds one model request with a fixed instruction. The regular terminal and web demo keep their existing lookup.
- **Checks** 485 tests passed with temporary PostgreSQL and simulated model responses. Live selection remains untested.

### 2026-12-29 — Moved LangChain into the agent package

- **Change** The [LangChain extractor](workflow/clinic_langchain/langchain_extractor.py) now lives in `workflow/clinic_langchain/`. The chat command stays the same. Both extractors still use the shared prompt and schema in `src/`.

### 2026-12-29 — Started tracking project changes

- **Change** Added this log and a reusable template so changes, reasons and test results have one place to go.
- **Files** [CHANGELOG.md](CHANGELOG.md) and [docs/CHANGE_TEMPLATE.md](docs/CHANGE_TEMPLATE.md).
- **Checks** Verified the local documentation links. No application code changed.

### 2026-12-29 — Added an optional LangChain extractor

- **Change** Run `python3 -m src.chat --langchain` to extract caller facts through LangChain. The original `python3 -m src.chat` command still uses the OpenAI SDK directly. Both use the existing prompt, masking and Pydantic schema.
- **Why** Try the new integration while keeping the original terminal workflow available.
- **Files** [Extractor](workflow/clinic_langchain/langchain_extractor.py), [terminal](src/chat.py), [dependencies](requirements.txt) and [tests](tests/test_langchain_extractor.py).
- **Checks** At the time of the change, 475 tests passed with temporary PostgreSQL, including five offline LangChain tests.
- **Still open** Live LangChain extraction has not been verified. The earlier live evaluation scores belong to the direct OpenAI integration.

## Starting point

This snapshot summarizes what existed when the log began. Earlier work is grouped by feature.

| Area | Existing behavior | Main files |
|---|---|---|
| Fictional clinic data | PostgreSQL stores patient charts, provider schedules, appointments and cases. | [Schema](database/schema.sql), [seed data](database/data/seed.json) |
| Clinic decisions | Python applies routing rules, checks identity and requires confirmation before saving a proposed change. | [Rules](src/rule_engine.py), [clinic](src/clinic.py), [identity](src/identity_flow.py) |
| Conversation | The terminal checks safety, remembers facts during a session and displays fixed replies. | [Conversation](src/conversation.py), [memory](src/memory.py), [replies](src/replies.py) |
| AI extraction | Python masks caller details and validates extracted facts. The prompt includes examples for family history and attempts to reveal instructions. | [Privacy](src/privacy.py), [prompt](prompts/turn_extraction.txt), [schema](src/extraction_schema.py) |
| Web demo | The React interface connects to a FastAPI demo using fictional in-memory data and simulated AI. | [Web app](web/src/App.tsx), [API](api/main.py) |

The separate evaluated copy included additional safety phrases and an evaluator. Those files were absent from this working folder when the log began.
