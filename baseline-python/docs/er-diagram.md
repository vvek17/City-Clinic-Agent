# ER Diagram (text / Mermaid)
```mermaid
erDiagram
  LOCATIONS ||--o{ SLOTS : hosts
  PROVIDERS ||--o{ SLOTS : offers
  PROVIDERS ||--o{ CARE_TEAMS : surgeon
  PROVIDERS ||--o{ CARE_TEAMS : app
  INSURANCE_PLANS ||--o{ PATIENTS : covers
  PATIENTS |o--o{ PATIENTS : guardian
  PATIENTS ||--o{ PATIENTS : subscriber
  PATIENTS ||--o{ APPOINTMENTS : books
  SLOTS ||--o{ APPOINTMENTS : "one active booking"
  PROVIDERS ||--o{ PROVIDER_LOCATIONS : works
  LOCATIONS ||--o{ PROVIDER_LOCATIONS : permits
  PATIENTS ||--o{ CARE_PROBLEMS : has
  PROVIDERS ||--o{ CARE_PROBLEMS : treats
  PATIENTS ||--o{ PRESCRIPTIONS : has
  PROVIDERS |o--o{ PRESCRIPTIONS : prescribes
  PATIENTS ||--o{ SURGERIES : has
  PATIENTS ||--o{ IMAGING_RECORDS : has
  PATIENTS |o--o{ CASES : opens
  QUEUES ||--o{ CASES : receives
  KNOWLEDGE_DOCUMENTS ||--o{ KNOWLEDGE_CHUNKS : chunked_into
  CONVERSATIONS ||--o{ TOOL_EXECUTION_LOGS : logs
  CONVERSATIONS ||--o{ AUDIT_LOGS : audited
```
Text: Patients book Slots (via Appointments, one active per slot) with Providers at Locations;
Providers form Care Teams; Patients have Surgeries, Imaging, Cases in Queues;
KB Documents chunk into embedded Chunks for RAG.
