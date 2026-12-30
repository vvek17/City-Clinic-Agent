# Data Dictionary
| Table/File | Key fields | Notes |
|---|---|---|
| patients | id, date_of_birth, age_years (seed only), insurance_plan_id, last_visit_date, last_provider_id, guardian_patient_id, guardian_name | 50 fictional; last visit drives new/established (3y rule) |
| patient contacts | phone, email, address | Family members can share these fields. guardian_patient_id links minors to an adult in patients. |
| patient coverage | insurance_id, insurance_plan_id, policy_id, subscriber_patient_id, eligibility_status, eligibility_checked_on | Member ID is unique. Policy and subscriber can be shared. Eligibility is per member. |
| patient intake | allergies[], medicines[], medical_history[], primary_body_part | JSON arrays of objects. Allergy entries carry substance, reaction and severity. Medicines carry name, strength, frequency and route. Conditions have onset year and status. Procedures link to surgery_id. Empty arrays mean none reported. |
| communication | emergency_contact, preferred_language, interpreter_required, accessibility_needs | Contact object includes name, relationship and phone. Accommodations are a text array. |
| providers | id, name, role surgeon/app, scope[], excludes[], blocked_weekdays[] | Ram/Sam/Kim/Ana/Ben/Mia + 12 APPs |
| locations | id, name, has_xray, arrival_minutes | North/South X-ray, West none |
| insurance_plans | id, name, in_network, plan_type | incl. not-accepted public plan |
| slots | id, provider_id, location_id, starts_at, slot_type, status, block_reason | UNIQUE(provider, starts_at); Ram no Fridays |
| appointments | id, patient_id, slot_id, visit_mode, visit_type, arrival_minutes | One non-cancelled row per slot. Booked visits use future slots. Cancelled rows can share a rebooked slot. |
| surgeries / imaging_records | patient_id, body_part, surgery_date or imaging_date, modality, source | post-op 90d / imaging 12mo & Mia 6mo checks |
| cases / queues | queue_id, provider_id, location_id, due_date, is_legal_request, case_type, urgency, history, medicine_name, days_left | History records opening, assignment and optional closure. Refill details link to the medication name.  refill/records/billing/surgery-time/vendor (no patient for vendors) |
| knowledge_documents/chunks | category, version, metadata, embedding vector(384) | RAG FAQs only; hard negatives included |
| conversations/tool_execution_logs/audit_logs | decision, rules_fired, idempotency_key | observability + idempotent tools |
| development/evaluation JSONL | scenario_id, category, patient_id, now, open_question, expected{decision,provider_id,queue_id,location_ids,visit_type,operation,urgency,arrival_minutes,rules_triggered,tool_calls} | 50 dev + 25 held-out |
| provider_locations | provider_id, location_id | Allowed sites for future slots |
| care_problems | patient_id, body_region, injury_type, treating_surgeon_id, last_app_id | From completed visits |
| prescriptions | patient_id, medicine_name, prescriber_id | Null means external or unknown |
