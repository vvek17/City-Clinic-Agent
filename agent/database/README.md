# How City Clinic uses its data

When a caller asks “When is my next appointment?”, the AI identifies the request. Python verifies the patient, asks PostgreSQL for their upcoming visits, and formats the reply. The AI never has to guess an appointment time.

These are five kinds of data in one project. Only some of them are used during a live conversation.

| Data | Where to look | How the app uses it today |
| --- | --- | --- |
| Patient and clinic records | [Seed data](data/seed.json) | SQL queries in live mode |
| Business rules | [Clinic rules](clinic_rules.json) | Python reads JSON and applies rules |
| Clinic knowledge | [Knowledge base](knowledge_base.json) | Loaded into PostgreSQL. FAQ search is planned |
| Text chunks and vectors | [Knowledge chunks](data/knowledge_chunks.json) | Demo numbers only. Semantic search is planned |
| Development scenarios | [50 example conversations](../development_dataset.jsonl) | Expected results for testing. Automated scoring is planned |

## 1. Patient records — find a specific visit

The seed file supplies the starting records for 50 fictional patients, 18 providers, 927 appointment slots and 74 appointments. The [schema](schema.sql) defines the tables. [load_seed.py](load_seed.py) fills them. After that, live mode reads the current database, so a new booking can show up without editing the seed file. The [offline demo](../api/demo_store.py) keeps its own copy in memory.

For “When is my next appointment?”, [get_appointments()](../src/database.py) connects two tables. An appointment tells us **who booked**. A slot tells us **when**.

```sql
-- Simplified version of the query Python sends through psycopg
SELECT a.id, s.starts_at
FROM appointments AS a
JOIN slots AS s ON s.id = a.slot_id
WHERE a.patient_id = %s
  AND a.status = 'booked'
  AND s.starts_at > %s
ORDER BY s.starts_at;
```

Python supplies the verified patient ID and the clinic's current time for the two `%s` placeholders. The first result is the next visit. If there are no results, there is no upcoming booked visit to display.

## 2. Business rules — decide what the clinic can do

**Caller:** “Can I book a visit for my 10-year-old?”

[load_rules()](../src/rule_engine.py) reads the JSON policy file. In the same file, `check_age()` compares the child's age with the clinic's minimum age. For a child under 12, Python returns the children's hospital referral and blocks booking. A search result cannot change that decision.

## 3. Clinic knowledge — find an approved explanation

**Caller:** “How early should I arrive?”

The knowledge base contains 14 documents. Each has an ID, title, category, version and text. The relevant document here is `kb_001`, “Arrival times”. Some instructions depend on the location or imaging, so a general answer should preserve those conditions.

The planned first step is PostgreSQL full-text search. It would match words in a public question to approved, current documents and return the text with its source ID. Two deliberately confusing examples, `kb_013` and `kb_014`, are for testing and should be excluded from answers.

## 4. Vectors — find similar meanings

**Caller:** “How much time should I leave before my visit?”

This could mean the same thing as the arrival question, even though the words differ. A **chunk** is a piece of document text. An **embedding** is a list of numbers that a model uses to represent text.

Today, [generate_embeddings.py](generate_embeddings.py) creates 14 chunks and uses word hashes to fill 384 numbers per chunk. These are placeholders. The app does not yet turn a caller's question into a vector.

The plan is to use the same model for documents and questions, then compare their vectors with pgvector. Combining word matches with meaning matches is called **hybrid search**. Python would still choose the permitted reply. Patient charts stay out of this search.

## 5. Development scenarios — check the agent's work

Each line of the development file is a separate JSON example with a caller message and an expected result. For example, a test can check whether a request for a child under 12 leads to a referral and skips slot search.

A future scoring script would run each example, compare the actual decision and tool calls with the expected ones, and report mismatches. Expected answers belong in the scorer and stay out of the caller's prompt and FAQ index.

**Quick guide:** Use SQL for records, Python rules for decisions, and the planned FAQ search for public information. Use the scenarios to check whether the whole flow works.
