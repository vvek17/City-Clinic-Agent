\set ON_ERROR_STOP on
BEGIN;
SET LOCAL TIME ZONE 'America/New_York';
SELECT version(), extversion AS pgvector FROM pg_extension WHERE extname='vector';
DO $$
DECLARE
  a appointments%ROWTYPE;
  blocked slots%ROWTYPE;
  old_slot slots%ROWTYPE;
  original slots%ROWTYPE;
BEGIN
  IF (SELECT count(*) FROM patients)<>50 OR (SELECT count(*) FROM appointments)<>74
    OR (SELECT count(*) FROM slots)<>927 OR (SELECT count(*) FROM knowledge_chunks)<>14
    OR (SELECT count(*) FROM prescriptions)<>42 OR (SELECT count(*) FROM care_problems)<>35
    OR (SELECT count(*) FROM provider_locations)<>49 THEN RAISE EXCEPTION 'seed incomplete'; END IF;
  SELECT * INTO STRICT a FROM appointments WHERE id='appt_012';
  SELECT * INTO STRICT original FROM slots WHERE id=a.slot_id;
  SELECT * INTO STRICT blocked FROM slots WHERE status='blocked' LIMIT 1;
  SELECT * INTO STRICT old_slot FROM slots WHERE status='past' AND NOT EXISTS
    (SELECT 1 FROM appointments a2 WHERE a2.slot_id=slots.id AND a2.status<>'cancelled') LIMIT 1;
  RAISE NOTICE 'PASS full seed';
  a.id := 'test_booking';
  BEGIN
    INSERT INTO appointments SELECT a.*;
    RAISE EXCEPTION 'duplicate accepted';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS duplicate rejected'; END;
  UPDATE appointments SET status='cancelled' WHERE id='appt_012';
  UPDATE slots SET status='open' WHERE id=a.slot_id;
  BEGIN
    INSERT INTO appointments SELECT a.*;
    UPDATE slots SET status='booked' WHERE id=a.slot_id;
    RAISE NOTICE 'PASS cancelled slot rebooked';
  END;
  BEGIN
    UPDATE appointments SET slot_id=blocked.id, provider_id=blocked.provider_id, location_id=blocked.location_id WHERE id=a.id;
    RAISE EXCEPTION 'blocked accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS blocked slot rejected'; END;
  BEGIN
    UPDATE appointments SET slot_id=old_slot.id, provider_id=old_slot.provider_id, location_id=old_slot.location_id WHERE id=a.id;
    RAISE EXCEPTION 'past accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS past slot rejected'; END;
  BEGIN
    UPDATE appointments SET provider_id='prov_ana' WHERE id=a.id;
    RAISE EXCEPTION 'provider mismatch accepted';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS provider mismatch rejected'; END;
  BEGIN
    UPDATE appointments SET location_id='loc_south' WHERE id=a.id;
    RAISE EXCEPTION 'location mismatch accepted';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS location mismatch rejected'; END;
  BEGIN
    original.id := 'test_overlap';
    original.starts_at := original.starts_at + interval '5 minutes';
    INSERT INTO slots SELECT original.*;
    RAISE EXCEPTION 'overlap accepted';
  EXCEPTION WHEN exclusion_violation THEN RAISE NOTICE 'PASS overlap rejected'; END;
END $$;
ROLLBACK;
