-- Optional fictional histories. Run in one transaction after load_seed.py.
-- Only newly inserted patients get visits. Reloading keeps existing charts intact.
SET LOCAL TIME ZONE 'America/New_York';
CREATE TEMP TABLE demo_history ON COMMIT DROP AS
SELECT * FROM (VALUES
  ('051','Maya','Brooks', DATE '1986-04-12','202-555-0101','18 Moonfern Lane',  'knee',    'prov_sam', DATE '2021-05-18'),
  ('052','Leo','Park',    DATE '1973-11-03','202-555-0102','27 Starling Walk',  'shoulder','prov_ana', DATE '2022-09-14'),
  ('053','Nina','Ellis',  DATE '1992-07-25','202-555-0103','39 Driftleaf Road', 'wrist',   'prov_ben', DATE '2023-12-22'),
  ('054','Omar','Reed',   DATE '1964-02-18','202-555-0104','41 Skyberry Court', 'hip',     'prov_kim', DATE '2024-06-11'),
  ('055','Zoe','Patel',   DATE '1998-08-09','202-555-0105','55 Cloudpine Way',  'knee',    'prov_sam', DATE '2025-10-16')
) AS demo(num,first_name,last_name,birthday,phone,street,part,doctor,visited);

-- Use the same ID on the patient, previous appointment and care team.
CREATE TEMP TABLE demo_added ON COMMIT DROP AS
WITH added AS (
  INSERT INTO patients (
    id, first_name, last_name, date_of_birth, phone, email, address,
    insurance_id, primary_body_part, subscriber_patient_id, emergency_contact,
    preferred_language, interpreter_required, accessibility_needs, policy_id,
    eligibility_checked_on, eligibility_status, allergies, medicines, medical_history,
    insurance_plan_id, last_visit_date, last_provider_id, last_location_id, preferred_location_id
  )
  SELECT 'pat_' || num, first_name, last_name, birthday, phone,
    lower(first_name || '.' || last_name) || '@example.com', street || ', Larkhaven, ZZ 00000',
    'FAKE-A-81000' || num, part, 'pat_' || num,
    jsonb_build_object('name','Ari ' || last_name,'relationship','sibling',
                       'phone','202-555-019' || right(num,1)),
    'English', false, '{}', 'FAKE-POL-' || num, DATE '2026-12-22', 'active',
    '[]', '[]', '[]', 'ins_a', visited, doctor, 'loc_north', 'loc_north'
  FROM demo_history d
  WHERE NOT EXISTS (
    SELECT 1 FROM patients p WHERE p.id = 'pat_' || d.num
      OR (lower(p.first_name) = lower(d.first_name) AND lower(p.last_name) = lower(d.last_name))
      OR (p.date_of_birth = d.birthday AND p.phone = d.phone)
  )
  RETURNING id
)
SELECT d.*, a.id, (d.visited + TIME '10:00') AT TIME ZONE 'America/New_York' AS visit_time
FROM demo_history d JOIN added a ON a.id = 'pat_' || d.num;

INSERT INTO slots (id,provider_id,location_id,starts_at,ends_at,slot_type,status)
SELECT 'demo_slot_' || num, doctor, 'loc_north', visit_time,
       visit_time + INTERVAL '30 minutes', 'routine', 'past'
FROM demo_added;

INSERT INTO appointments (id,patient_id,slot_id,provider_id,location_id,body_part,
                          visit_type,status,arrival_minutes,created_at)
SELECT 'demo_visit_' || num, id, 'demo_slot_' || num, doctor, 'loc_north', part,
       'new', 'completed', 20, visit_time - INTERVAL '10 days'
FROM demo_added;

INSERT INTO care_problems (patient_id,body_region,treating_surgeon_id)
SELECT id, part, doctor FROM demo_added;
