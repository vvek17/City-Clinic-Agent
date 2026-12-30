-- City Clinic Router MVP schema (PostgreSQL + pgvector)
-- All data fictional. Hard safety/scheduling rules live in clinic_rules.json + code, not RAG.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE locations (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, has_xray BOOLEAN NOT NULL,
  arrival_minutes INT CHECK (arrival_minutes IS NULL OR arrival_minutes > 0),
  holiday_skeleton_crew BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE providers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, role TEXT NOT NULL CHECK (role IN ('surgeon','app')),
  scope TEXT[] NOT NULL DEFAULT '{}', excludes TEXT[] NOT NULL DEFAULT '{}',
  blocked_weekdays TEXT[] NOT NULL DEFAULT '{}'
);
CREATE TABLE care_teams (
  surgeon_id TEXT NOT NULL REFERENCES providers(id), app_id TEXT NOT NULL REFERENCES providers(id),
  PRIMARY KEY (surgeon_id, app_id)
);
CREATE TABLE insurance_plans (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, in_network BOOLEAN NOT NULL, plan_type TEXT NOT NULL
);
CREATE TABLE patients (
  id TEXT PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
  date_of_birth DATE NOT NULL,
  phone TEXT NOT NULL, email TEXT NOT NULL, address TEXT NOT NULL,
  insurance_id TEXT NOT NULL UNIQUE, primary_body_part TEXT NOT NULL,
  guardian_patient_id TEXT REFERENCES patients(id) DEFERRABLE INITIALLY DEFERRED,
  subscriber_patient_id TEXT NOT NULL REFERENCES patients(id) DEFERRABLE INITIALLY DEFERRED,
  CHECK (guardian_patient_id <> id),
  emergency_contact JSONB NOT NULL CHECK (jsonb_typeof(emergency_contact) = 'object'),
  preferred_language TEXT NOT NULL, interpreter_required BOOLEAN NOT NULL, accessibility_needs TEXT[] NOT NULL,
  policy_id TEXT NOT NULL, eligibility_checked_on DATE NOT NULL,
  eligibility_status TEXT NOT NULL CHECK (eligibility_status IN ('active','inactive','pending')),
  allergies JSONB NOT NULL CHECK (jsonb_typeof(allergies) = 'array'),
  medicines JSONB NOT NULL CHECK (jsonb_typeof(medicines) = 'array'),
  medical_history JSONB NOT NULL CHECK (jsonb_typeof(medical_history) = 'array'),
  insurance_plan_id TEXT NOT NULL REFERENCES insurance_plans(id),
  last_visit_date DATE, last_provider_id TEXT REFERENCES providers(id),
  last_location_id TEXT REFERENCES locations(id), preferred_location_id TEXT REFERENCES locations(id),
  guardian_name TEXT, is_fictional BOOLEAN NOT NULL DEFAULT TRUE CHECK (is_fictional)
);
CREATE TABLE slots (
  id TEXT PRIMARY KEY, provider_id TEXT NOT NULL REFERENCES providers(id),
  location_id TEXT NOT NULL REFERENCES locations(id),
  starts_at TIMESTAMPTZ NOT NULL, ends_at TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
  slot_type TEXT NOT NULL CHECK (slot_type IN ('routine','acute','follow_up')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','booked','blocked','past')),
  block_reason TEXT, CHECK ((status = 'blocked') = (block_reason IS NOT NULL)),
  UNIQUE (provider_id, starts_at)
);
CREATE INDEX idx_slots_open ON slots(status, starts_at);
CREATE TABLE appointments (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
  slot_id TEXT NOT NULL REFERENCES slots(id), provider_id TEXT NOT NULL REFERENCES providers(id),
  location_id TEXT NOT NULL REFERENCES locations(id), body_part TEXT NOT NULL,
  visit_type TEXT NOT NULL CHECK (visit_type IN ('new','evaluation','follow_up')),
  status TEXT NOT NULL DEFAULT 'booked' CHECK (status IN ('booked','cancelled','completed','no_show')),
  arrival_minutes INT NOT NULL CHECK (arrival_minutes > 0), created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE surgeries (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
  provider_id TEXT NOT NULL REFERENCES providers(id), surgery_type TEXT NOT NULL,
  body_part TEXT NOT NULL, surgery_date DATE NOT NULL
);
CREATE TABLE imaging_records (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
  body_part TEXT NOT NULL, modality TEXT NOT NULL, imaging_date DATE NOT NULL,
  location_id TEXT REFERENCES locations(id), source TEXT NOT NULL DEFAULT 'clinic'
);
CREATE TABLE queues (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL);
CREATE TABLE cases (
  id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(id), queue_id TEXT NOT NULL REFERENCES queues(id),
  case_type TEXT NOT NULL, urgency TEXT NOT NULL CHECK (urgency IN ('routine','urgent')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  history JSONB NOT NULL CHECK (jsonb_typeof(history) = 'array'),
  medicine_name TEXT, days_left INT CHECK (days_left >= 0),
  CHECK ((case_type = 'refill') = (medicine_name IS NOT NULL AND days_left IS NOT NULL)),
  summary TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE conversations (
  id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(id), channel TEXT NOT NULL,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(), outcome TEXT
);
CREATE TABLE tool_execution_logs (
  id BIGSERIAL PRIMARY KEY, conversation_id TEXT REFERENCES conversations(id),
  tool_name TEXT NOT NULL, idempotency_key TEXT UNIQUE, input JSONB NOT NULL DEFAULT '{}',
  output JSONB NOT NULL DEFAULT '{}', success BOOLEAN NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE audit_logs (
  id BIGSERIAL PRIMARY KEY, conversation_id TEXT REFERENCES conversations(id),
  decision TEXT NOT NULL, rules_fired TEXT[] NOT NULL DEFAULT '{}', reason TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE knowledge_documents (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, version INT NOT NULL DEFAULT 1,
  body TEXT NOT NULL, metadata JSONB NOT NULL DEFAULT '{}', is_current BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (title, version)
);
CREATE TABLE knowledge_chunks (
  id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
  chunk_index INT NOT NULL, body TEXT NOT NULL, metadata JSONB NOT NULL DEFAULT '{}',
  embedding vector(384), UNIQUE (document_id, chunk_index)
);
CREATE INDEX idx_patients_last_visit ON patients(last_visit_date);
CREATE INDEX idx_cases_queue_status ON cases(queue_id, status);
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE slots ADD CONSTRAINT slot_identity UNIQUE (id,provider_id,location_id),
  ADD CONSTRAINT provider_no_overlap EXCLUDE USING gist
    (provider_id WITH =, tstzrange(starts_at,ends_at,'[)') WITH &&);
ALTER TABLE appointments
  ADD COLUMN visit_mode text NOT NULL DEFAULT 'in_person' CHECK (visit_mode IN ('in_person','video')),
  ADD CONSTRAINT appointment_matches_slot FOREIGN KEY (slot_id,provider_id,location_id)
    REFERENCES slots(id,provider_id,location_id);
CREATE UNIQUE INDEX appointment_active_slot ON appointments(slot_id) WHERE status <> 'cancelled';

CREATE FUNCTION check_bookable_slot() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_slot slots%ROWTYPE;
BEGIN
  SELECT * INTO STRICT current_slot FROM slots WHERE id=NEW.slot_id FOR UPDATE;
  IF current_slot.status IN ('blocked','past') THEN
    RAISE EXCEPTION 'Slot % is unavailable', NEW.slot_id USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER guard_booking BEFORE INSERT OR UPDATE ON appointments
FOR EACH ROW WHEN (NEW.status='booked') EXECUTE FUNCTION check_bookable_slot();

CREATE TABLE provider_locations (
  provider_id text REFERENCES providers, location_id text REFERENCES locations,
  PRIMARY KEY(provider_id,location_id)
);
CREATE TABLE care_problems (
  patient_id text NOT NULL REFERENCES patients, body_region text, injury_type text,
  treating_surgeon_id text NOT NULL REFERENCES providers, last_app_id text REFERENCES providers,
  UNIQUE NULLS NOT DISTINCT (patient_id,body_region,injury_type)
);
CREATE TABLE prescriptions (
  patient_id text REFERENCES patients, medicine_name text, prescriber_id text REFERENCES providers,
  PRIMARY KEY(patient_id,medicine_name)
);
ALTER TABLE cases ADD COLUMN provider_id text REFERENCES providers,
  ADD COLUMN location_id text REFERENCES locations, ADD COLUMN due_date date,
  ADD COLUMN is_legal_request boolean NOT NULL DEFAULT false;
