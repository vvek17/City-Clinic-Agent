# City Clinic Router decisions

The snapshot is fictional. Its clock is Wednesday, December 23, 2026 at 15:00 in America/New_York. The calendar ends January 15, 2027. The validator compares the patient list to the original SHA-256 in `docs/patients.sha256`, using UTF-8 JSON with sorted object keys, compact separators and unchanged array order. `docs/original_visits.json` records the original patient, provider, slot, location and start for each appointment ID.

## Invented demo values

- The six additional APP names are Max, Nia, Gus, Lou, Kit and Joy. The pairs in clinic_rules.json each belong to one surgeon. Only Dr. Kim among surgeons works at West. APPs can work at all three sites.
- The South holiday crew on December 28–31 is Ram and Ben with Dan, Sue, Gus and Lou. Other daily assignments rotate across available sites, anchored by existing bookings. An APP working day follows the clinic calendar and holiday staffing. Dr. Ram's Friday restriction applies to him.
- Demo-day surgeon slots begin at 15:00 and 16:00. APP follow-ups begin at 15:00 and 15:15. The prescribed acute starts are 15:30 and 16:00. Only Dan's 16:00 South acute slot is open. On later working days surgeons have 30-minute capacity at 09:00, 11:00 and 14:00. APPs have 15-minute follow-ups at 09:00 and 09:15 and 30-minute acute slots at 09:30 and 10:00. A 30-minute slot can hold a shorter visit. The existing December 30 meeting block remains.
- appt_001 and appt_003 move to North on December 24. On January 4 appt_004 goes to West and appt_005, appt_011 and appt_013 go to North. On January 5 appt_010 and appt_014 go to North. Existing surgeons stay the same. Only appt_012 changes arrival without moving.
- Earlier surgeon and APP visits for the six requested patients use North at 10:00, shifted back to weekdays. Only the six specified completed visits change type. Historical knee and wrist treatment remains intact. A fracture alone has no known region. The scheduled hip replacement on December 24 has no past procedure entry.
- The prescribers for pat_005, pat_009, pat_012 and pat_020 are their treating surgeons. All other prescriptions have a null prescriber. No synthetic prescription is evidence of a medical recommendation.
- Caller wording, timing details beyond those supplied, and incidental facts such as unavailable films are fixtures. The Saturday emergency uses December 26. In eval_019 pat_006 is a new patient with an upcoming appointment. Mention that appointment. A booking label describes the eligible route, not an instruction to duplicate an existing visit.
- `now` and `open_question` describe the scenario. Nullable result fields are inside `expected`. Empty locations mean that no site is selected. A null arrival can depend on which site is chosen. A provider with a staff case identifies the requested specialty or treating clinician. Expected tool calls are labels only.

## Boundaries and questions

- Arrival precedence is on-site imaging, South, new patient, then established patient.
- Unconfirmed foot and ankle cutoff: route injuries up to and including six weeks old to Dr. Ram. For older injuries use `flag_unknown` pending confirmation. This cutoff does not extend acute slot eligibility.
- Unconfirmed insurance handling: use `flag_unknown` for other out-of-network plans, unlisted plans and inactive or pending eligibility. Public out-of-network plans use `decline_insurance`.
- New hip patients under 60 currently go to Kim. Should Ram replace Kim for these patients?
- Who should receive elbow, forearm or shoulder fractures and long-term foot or ankle pain? Until agreed, flag unknown.
- Can an APP see a minor in an acute slot? Until agreed, flag unknown and offer Ram. Ask the injury-source question first in the designated new-injury examples.
- Video visits are out of scope for this version. Existing telemedicine rules and scenarios remain unchanged.
- The database uses the slot status for past and blocked capacity. Booking and cancellation transactions must maintain the slot status. Cancelled rows remain for history. The schedule fixture is frozen to the demo clock.

## Gap 2 — Unknown surgery status

**Status — fixed in Phase 3.6 before connecting the LLM.**

When a caller reports an unrecognized symptom and recent surgery status is unknown,
ask “Have you had surgery in the last 90 days, including elsewhere?” before asking
them to clarify the symptom code. Keep emergencies and known postoperative concerns first.

## Routing decisions

- A hot, swollen calf always triggers the emergency message. Add nurse triage only for surgery within the last 90 days, including day 90.
- When a guardian sends another adult to bring a minor, route the request to the front desk for review. Staff confirm the guardian's permission and check the accompanying adult's photo ID at the visit. The agent does not approve the arrangement or collect ID documents.

### Gap 8 — Suspected fracture

Handle emergency signs, recent surgery, work or accident injuries and worsening symptoms first. Otherwise propose a routine front desk case labeled `suspected_fracture` without choosing a doctor. A likely joint replacement still routes by joint. For example, a likely knee replacement routes to Dr. Kim in `dev_007`.

### Gap 9 — Uncertain injury

Ask about injury once. If the caller is still unsure, set `new_injury` to `still_unsure` for this request only and continue the normal symptom questions. This adds no database field. Mild symptoms with no recent surgery can proceed to ordinary booking when a provider matches. If the clinic cannot match a doctor, propose a routine front desk case labeled `uncertain_injury`.

Both review cases require an exact lowercase `yes` to the current offer. Anything else discards it without saving. Neither review creates an appointment.

## Evaluation reporting

This file partly describes `eval_019`. Report the final score twice using the same scoring method, once with all 25 scenarios and once with the 24 remaining after excluding `eval_019`. Show the numerator and denominator for each score.

## Upgrade scope

The migration preserves existing appointment rows, backfills care problems, provider locations and prescription links, and changes the schema. It does not replace an existing clinic calendar with fictional demo bookings. Use a fresh database for the regenerated schedule. Neither migration nor loader deletes an existing dataset.

## Phase 4 — One prompt and fixed Python replies

Use Prompt 1 for extraction and fixed Python replies. Reconsider Prompt 2 only after testing the development scenarios. Part 4A prepares inputs and validates extractions offline. Memory, replies, registration integration and model calls are outside Part 4A.

- Python must mask phone numbers, IDs, insurance member numbers, birth dates and addresses before sending a message to the model.
- Python must check each extracted quote against the masked message. The original message must stay out of quote validation.
- “I'm new here” never creates a record. Python must check for an existing chart and get an exact `yes` before creating one.
- Include `guardian_delegate` in the extraction schema's allowed request intents.
- Fill every Part B placeholder in one pass over the original template. Serialize each value with `json.dumps`, then replace every literal `<` in the serialized text with the six characters `\u003c`. In Python, use `json.dumps(value).replace("<", "\\u003c")`. Never interpret placeholder-like text inside an inserted value.

### Part 4B — What counts as yes

A short positive reply on its own counts as yes, in any capitals: `yes`, `YES`, `Yes`, `YEs`, `yeah`, `yep`, `ok`, `okay`, `sure`, `yes please`, `confirm`, `correct`. Spaces, commas and a final `.` or `!` are ignored. The conversation layer then calls `confirm` with `reply="yes"`, so the clinic's exact-yes checks are unchanged. A longer message that starts with yes, such as "Yes, actually wait, can we make it Friday instead?", is not a yes. It goes to the model, and a change there discards the offer. This replaces the "exact lowercase `yes`" wording above for caller replies.

## Later: Jev API (TypeSafe AI)

Jev cannot generate the quotes, refs or free text needed to fill `TurnExtraction`. Keep OpenAI as the main extractor. These two uses are plans only.

- **Backup router.** If the main AI fails twice or marks the request unclear, ask Jev one multiple-choice question, “What does the caller most likely want?” Options are book, cancel, reschedule, refill, history, staff and not sure. Python asks the caller to confirm the suggested intent. On low confidence, show the fixed menu.
- **Symptom options.** For symptoms such as fever, Jev may choose only from clinic-approved options (book, triage nurse, ask a pharmacist, 911 if severe). Never suggest medicine or name a store. Recent surgery plus fever always goes to the triage nurse.

For both uses, run the local emergency check first. Jev receives only the masked message. It never overrides a safety question, books, cancels, saves anything or answers “yes” for the caller.

### Part 4C — Thoughts of self-harm

Python checks every message for thoughts of self-harm before anything else, even in emergency mode and when the AI is down. A clear mention, about the caller or someone else, gets crisis support and stops routine work for the session: "I'm really sorry you're going through this. You don't have to face it alone. Please call or text 988 now to reach the 988 Suicide & Crisis Lifeline. If you or someone else is in immediate danger, call 911. I've stopped scheduling so you can get help." A mention softened by "not", "never", "used to", "years ago" or similar is asked about, never ignored. Only a clear "no" continues, with "If that changes, you can call or text 988 at any time." When the AI reports a possible danger and its quote contains self-harm words, the caller also gets crisis support. Known limit: a misspelled mention that only the AI understands gets the general 911 emergency message, because the extraction schema has no separate self-harm sign. The prompt and schema are unchanged.
