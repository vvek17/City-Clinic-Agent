# Phase 3 | PostgreSQL tools

From the project folder run `/usr/bin/python3 src/main.py`. The demo uses the fixed
clinic clock of December 23, 2026 at 3 pm in New York. Use fictional details only.

## Emergency and postoperative demo

The first prompt runs before login or a database connection. Try these inputs
in separate runs. Use short codes or their spaced equivalents, not full sentences.

- `unknown_code, chest pain` shows the emergency message first. An unknown
  code alone prompts a recent surgery check before code clarification.
- `hot_swollen_calf` or `hot, swollen calf` always shows the emergency message.
  The legacy code `hot_swollen_calf_post_op` also works. Only a surgery within
  90 days, including day 90, adds nurse triage to the emergency response.
- `post_op_concern` demonstrates nurse triage without a patient lookup.
  The demo does not perform a live transfer.

## Guardian sending another adult

Press Enter at the emergency prompt and enter `guardian_delegate` at the ID prompt.
This starts a private request without showing visit history. For the fictional demo,
answer yes to the guardian question and enter Ella Garcia, 2012-10-10, 202-555-0134,
then the linked guardian Ivan Ali, 1971-11-04, 202-555-0134. The signed-in menu also
offers `guardian_delegate` on the child's chart.

Only typing exactly `yes` at the final prompt creates a routine front desk case
on the child's chart. Any other reply discards the offer. The case asks staff to
review the arrangement. The program grants no permission and collects no documents.

## First walkthrough

1. Press Enter for no emergency flags.
2. Enter patient ID `pat_008`, phone `202-555-0108` and birth date `2007-07-16`.
3. Answer `no` to guardian participation for this adult.
4. Type `insurance` for plan details or `list` for upcoming appointments.
5. Type `book`, enter `knee`, and answer `no` to the injury and symptom prompts for this demonstration.
6. Choose a listed slot ID. A blank selection takes you back. Only `yes` at the save prompt commits a change.
7. Use `list` again. Copy the appointment ID for `reschedule` or `cancel`. Type `quit` to close the session.

For a shared phone example use `pat_005`, `202-555-0134`, `2012-10-10`, then
`yes`, guardian `pat_034` and guardian birth date `1971-11-04`. Try `list`.
For a refill use `pat_020`, `202-555-0120`, `1959-04-22`, `no`, then `refill` and `Losartan`.

## How the code fits together

- `src/main.py` opens one connection and one dictionary cursor for the entire menu. Both close when you quit. Each query finishes reading its rows before another query uses the cursor.
- `src/database.py` contains internal, parameterized queries. Its functions now take a cursor as the first argument. Keep them behind the verified session.
- `src/clinic.py` checks the demo identity, collects facts for the rule engine and filters real slot rows. Preview is read-only. Confirmation rechecks the proposed change under a patient lock. A short transaction saves all related changes together or rolls them back. Each simultaneous caller needs a separate session.
- A shared phone alone never establishes identity. These fictional ID, phone, birth date and guardian checks demonstrate the workflow. They are insufficient for production authentication. The terminal uses structured input, no model, and no live transfers. It reports requests for more information so you can retry. It does not interpret free text or video visits.

## Setup and tests

Install `python3 -m pip install -r requirements-database.txt` in the interpreter used to run the program. The existing Mac defaults are a temporary PostgreSQL socket and database `final_check`. Override with `PGHOST` and `PGDATABASE` for another loaded database. PostgreSQL must be running. See README for initial loading.

Run `RUN_CLINIC_DB_TESTS=1 /usr/bin/python3 -m pytest -q` with PostgreSQL client tools available, pgvector installed, and a local role allowed to create test databases. Tests create a uniquely named database, load the schema and fictional seed, and remove that test database afterward. With the environment flag omitted, the PostgreSQL suite is skipped.

## Phase 3.5 | Returning patients and registration

Use fictional details only. Press Enter for no emergency flags, then press Enter
again at the ID prompt. Try Vera Shah, born `1949-09-20`, phone `202-555-0121`.
Her last completed appointment was a knee visit with Dr. Kim on 2022-12-23.
The chart records the body part and visit type. It has no detailed reason or diagnosis.
Type `history` to see this again or `profile` to review and change contact details.

Next time, enter `CC-000021` with the same phone and birthday and answer `no`
to the guardian prompt. This reusable ID is an alias derived from `pat_021`.
Both IDs lead to the same history. Neither ID alone verifies a caller.
After three years away, scheduling treats a returning patient as new while
keeping the existing chart.

If details partially match, ask the front desk to check them. If there is no
match, the menu offers registration. Review the form and confirm to save.
Use a fictional 202-555-01xx phone, example.com email, invented street,
and matching demo insurance fields such as `ins_a` and `FAKE-A-12345678`.
New or changed coverage stays pending until staff review. A routine booking
request during that time goes to the front desk. Staff verification is outside this demo.
Reported medicines do not create prescriptions.

Under 12s are referred to the nearest children's hospital. For ages 12–17
the demo requires a participating adult guardian with an existing chart.
Separate family plans or phone numbers require staff review. Use the same
connection and cursor throughout the session.

## Five returning patients for a live demo

Run `/usr/bin/python3 src/main.py`. Press Enter twice, then enter the first
name, last name, birthday and phone in that order. Type `quit` to finish.
To demonstrate repeat access, restart and enter the clinic ID, phone,
birthday and `no` for the guardian question. All five patients are adults.

| Fictional patient | Birthday | Phone | Clinic ID | Last completed visit | Scheduling on 2026-12-23 |
|---|---|---|---|---|---|
| Maya Brooks | 1986-04-12 | 202-555-0101 | CC-000051 | 2021-05-18, knee, Dr. Sam | New |
| Leo Park | 1973-11-03 | 202-555-0102 | CC-000052 | 2022-09-14, shoulder, Dr. Ana | New |
| Nina Ellis | 1992-07-25 | 202-555-0103 | CC-000053 | 2023-12-22, wrist, Dr. Ben | New |
| Omar Reed | 1964-02-18 | 202-555-0104 | CC-000054 | 2024-06-11, hip, Dr. Kim | Established |
| Zoe Patel | 1998-08-09 | 202-555-0105 | CC-000055 | 2025-10-16, knee, Dr. Sam | Established |

Try Maya and Zoe to demonstrate how the time since a knee visit affects scheduling.
Both keep their original charts. Each has one completed appointment and no detailed
clinical notes. The previous appointment type describes that visit only.

The five charts are an optional addition to the 50-patient seed. To restore them
after rebuilding the demo database, run the following after loading the seed.
Existing patients are skipped on repeat imports.

```sh
psql -X -h "${PGHOST:-/tmp/ccdb.ozZjHEZO}" -d "${PGDATABASE:-final_check}" -1 -v ON_ERROR_STOP=1 -f data/returning_demo.sql
```
