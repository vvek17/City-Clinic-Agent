BEGIN;
DROP INDEX IF EXISTS idx_kb_chunks_embedding;
ALTER TABLE patients DROP COLUMN age_years;
ALTER TABLE appointments DROP CONSTRAINT appointments_slot_id_key;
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

INSERT INTO provider_locations
SELECT p.id,l.id FROM providers p CROSS JOIN locations l
WHERE l.id <> 'loc_west' OR p.role='app' OR p.id='prov_kim';
INSERT INTO prescriptions(patient_id,medicine_name,prescriber_id)
SELECT p.id,m->>'name',CASE WHEN p.id IN ('pat_005','pat_009','pat_012','pat_020') THEN p.last_provider_id END
FROM patients p CROSS JOIN LATERAL jsonb_array_elements(p.medicines) m;
UPDATE cases c SET provider_id=r.prescriber_id FROM prescriptions r
WHERE c.patient_id=r.patient_id AND c.medicine_name=r.medicine_name AND c.case_type='refill';
INSERT INTO care_problems
SELECT a.patient_id, NULLIF(a.body_part,'fracture'), CASE WHEN a.body_part='fracture' THEN 'fracture' END,
  (array_agg(a.provider_id ORDER BY s.starts_at DESC) FILTER(WHERE p.role='surgeon'))[1],
  (array_agg(a.provider_id ORDER BY s.starts_at DESC) FILTER(WHERE p.role='app'))[1]
FROM appointments a JOIN slots s ON a.slot_id=s.id JOIN providers p ON p.id=a.provider_id
WHERE a.status='completed' GROUP BY a.patient_id,a.body_part;
COMMIT;
