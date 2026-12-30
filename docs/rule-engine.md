# Trying the fictional rule engine

Run these commands from the project root. The demo uses Python 3.9+ and Pydantic 2.
If dependencies are missing, use `python3 -m pip install -r requirements-engine.txt` in a virtual environment.

```bash
python3 src/rule_engine.py
python3 src/rule_engine.py '{"symptoms":["knee_pain","chest_pain"]}'
python3 src/rule_engine.py '{"intent":"book","age":14,"body_part":"shoulder"}'
python3 src/rule_engine.py '{"intent":"book","age":14,"guardian_confirmed":true,"body_part":"shoulder","insurance":"in_network","has_imaging":false,"has_symptoms":false}'
python3 src/rule_engine.py '{"intent":"refill","days_left":2,"prescriber_id":"prov_ram"}'
python3 -m pytest -q tests/test_rule_engine.py
```

Start with the comments above `evaluate()` and `check_emergency()` in `src/rule_engine.py`. The Request class lists the accepted JSON fields. Each invocation is independent. To answer a question, rerun the same request with the missing field added.

Use normalized symptom codes from clinic_rules.json. Plain text, unrecognized symptom codes and omitted information cannot be relied on for emergency detection. Use only fictional inputs. The program has no identity verification, medical assessment, database actions, live transfers, or natural-language understanding.

Supply verified facts for one problem. A missing last visit means no previous visit in this snapshot. Surgery dates include outside operations. Provide the current treating surgeon, last APP and existing appointment only for the relevant problem. The clock defaults to the clinic demo time. Dates use YYYY-MM-DD.

A missing or null intent produces a question after emergency and postoperative checks. Only intents listed in `SUPPORTED_INTENTS` can start routine routing. Unrecognized intents return `unsupported`. Patient lookup belongs in `identify()` in `src/main.py`. An unresolved clinic policy for a supported request can still produce `flag_unknown`.

Use `false` only for an actual negative answer. Omitted and null answers remain unknown. For records, referrals and forms, provide both `deadline_stated` and `is_legal_request`. For routine booking and follow-up, provide the caller's answer to `has_symptoms` if no symptom or injury information is available. Rescheduling does not require that answer.

A search_slots decision gives eligible search criteria. Availability, capacity, permission and confirmation still need checking. A case, transfer or cancel decision only describes a proposed action. No tools run.

Use `new_injury="uncertain"` before asking about an injury and `new_injury="still_unsure"` if the caller remains unsure after one question. Continue the symptom questions and offer routine scheduling if appropriate. An unmatched specialty goes to front desk review. Acute eligibility may need `pain_days` when function is affected. Enter zero only for an explicit report of no pain.

Use `body_part="wrist", problem="fracture"` for a reported confirmed wrist fracture, or `body_part="knee", problem="knee_replacement"` for a knee replacement visit. Use `suspected_problem="fracture"` for a caller’s guess. In the terminal, use `wrist fracture`, `knee replacement` or `possible wrist fracture` in the body part prompt.
