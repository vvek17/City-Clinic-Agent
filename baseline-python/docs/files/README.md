# Python baseline file guide

Follow a caller message through the application, then explore the data and tests. Each guide links to its original file and has room for your notes.

[Back to project](../../README.md)

## Conversation and AI

| Guide | Original file |
| --- | --- |
| [01 · Terminal chat](01-terminal-chat/README.md) | [`src/chat.py`](../../src/chat.py) |
| [02 · Conversation flow](02-conversation-flow/README.md) | [`src/conversation.py`](../../src/conversation.py) |
| [03 · Privacy masking](03-privacy-masking/README.md) | [`src/privacy.py`](../../src/privacy.py) |
| [04 · Prompt assembly](04-prompt-assembly/README.md) | [`src/prompt_builder.py`](../../src/prompt_builder.py) |
| [05 · Extraction instructions](05-extraction-instructions/README.md) | [`prompts/turn_extraction.txt`](../../prompts/turn_extraction.txt) |
| [06 · Message template](06-message-template/README.md) | [`prompts/turn_message.txt`](../../prompts/turn_message.txt) |
| [07 · OpenAI connection](07-openai-connection/README.md) | [`src/openai_extractor.py`](../../src/openai_extractor.py) |
| [08 · Structured output](08-structured-output/README.md) | [`src/extraction_schema.py`](../../src/extraction_schema.py) |
| [09 · Converting facts](09-converting-facts/README.md) | [`src/adapter.py`](../../src/adapter.py) |
| [10 · Session memory](10-session-memory/README.md) | [`src/memory.py`](../../src/memory.py) |
| [11 · Fixed replies](11-fixed-replies/README.md) | [`src/replies.py`](../../src/replies.py) |

## Clinic decisions

| Guide | Original file |
| --- | --- |
| [12 · Menu interface](12-menu-interface/README.md) | [`src/main.py`](../../src/main.py) |
| [13 · Patient registration](13-patient-registration/README.md) | [`src/registration.py`](../../src/registration.py) |
| [14 · Clinic session](14-clinic-session/README.md) | [`src/clinic.py`](../../src/clinic.py) |
| [15 · Routing decisions](15-routing-decisions/README.md) | [`src/rule_engine.py`](../../src/rule_engine.py) |
| [16 · Clinic policy](16-clinic-policy/README.md) | [`clinic_rules.json`](../../clinic_rules.json) |
| [17 · Database access](17-database-access/README.md) | [`src/database.py`](../../src/database.py) |
| [18 · Application package](18-application-package/README.md) | [`src/__init__.py`](../../src/__init__.py) |

## Data and setup

| Guide | Original file |
| --- | --- |
| [19 · Database schema](19-database-schema/README.md) | [`schema.sql`](../../schema.sql) |
| [20 · Fictional records](20-fictional-records/README.md) | [`data/seed.json`](../../data/seed.json) |
| [21 · Data loader](21-data-loader/README.md) | [`load_seed.py`](../../load_seed.py) |
| [22 · Returning patients](22-returning-patients/README.md) | [`data/returning_demo.sql`](../../data/returning_demo.sql) |
| [23 · Schedule migration](23-schedule-migration/README.md) | [`migrations/001_schedule.sql`](../../migrations/001_schedule.sql) |
| [24 · Clinic information](24-clinic-information/README.md) | [`knowledge_base.json`](../../knowledge_base.json) |
| [25 · Document processing](25-document-processing/README.md) | [`generate_embeddings.py`](../../generate_embeddings.py) |
| [26 · Document chunks](26-document-chunks/README.md) | [`data/knowledge_chunks.json`](../../data/knowledge_chunks.json) |
| [27 · Development examples](27-development-examples/README.md) | [`development_dataset.jsonl`](../../development_dataset.jsonl) |
| [28 · Installation entry point](28-installation-entry-point/README.md) | [`requirements.txt`](../../requirements.txt) |
| [29 · PostgreSQL dependencies](29-postgresql-dependencies/README.md) | [`requirements-database.txt`](../../requirements-database.txt) |
| [30 · Engine dependencies](30-engine-dependencies/README.md) | [`requirements-engine.txt`](../../requirements-engine.txt) |
| [31 · Git exclusions](31-git-exclusions/README.md) | [`.gitignore`](../../.gitignore) |

## Tests and checks

| Guide | Original file |
| --- | --- |
| [32 · Terminal tests](32-terminal-tests/README.md) | [`tests/test_chat.py`](../../tests/test_chat.py) |
| [33 · Conversation tests](33-conversation-tests/README.md) | [`tests/test_conversation.py`](../../tests/test_conversation.py) |
| [34 · Extractor tests](34-extractor-tests/README.md) | [`tests/test_openai_extractor.py`](../../tests/test_openai_extractor.py) |
| [35 · Extraction pipeline tests](35-extraction-pipeline-tests/README.md) | [`tests/test_phase4a.py`](../../tests/test_phase4a.py) |
| [36 · Routing tests](36-routing-tests/README.md) | [`tests/test_rule_engine.py`](../../tests/test_rule_engine.py) |
| [37 · Database integration tests](37-database-integration-tests/README.md) | [`tests/test_database.py`](../../tests/test_database.py) |
| [38 · Clarification tests](38-clarification-tests/README.md) | [`tests/test_clarification.py`](../../tests/test_clarification.py) |
| [39 · Reliability tests](39-reliability-tests/README.md) | [`tests/test_reliability.py`](../../tests/test_reliability.py) |
| [40 · Crisis response tests](40-crisis-response-tests/README.md) | [`tests/test_self_harm.py`](../../tests/test_self_harm.py) |
| [41 · Safety priority tests](41-safety-priority-tests/README.md) | [`tests/test_step1_safety.py`](../../tests/test_step1_safety.py) |
| [42 · Input validation tests](42-input-validation-tests/README.md) | [`tests/test_step3_validation.py`](../../tests/test_step3_validation.py) |
| [43 · Handwritten extractions](43-handwritten-extractions/README.md) | [`tests/turn_examples.json`](../../tests/turn_examples.json) |
| [44 · Schedule checks](44-schedule-checks/README.md) | [`tests/check_schedule.py`](../../tests/check_schedule.py) |
| [45 · SQL constraint checks](45-sql-constraint-checks/README.md) | [`tests/postgres.sql`](../../tests/postgres.sql) |
| [46 · Test package](46-test-package/README.md) | [`tests/__init__.py`](../../tests/__init__.py) |
