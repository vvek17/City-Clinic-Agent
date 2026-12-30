"""Assertions on the fictional snapshot only."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
PAIRS = {"ram":"dan sue", "sam":"roy ann", "kim":"bob may",
         "ana":"max nia", "ben":"gus lou", "mia":"kit joy"}
PRIOR = {"pat_012":"bob","pat_014":"gus","pat_020":"dan","pat_022":"may","pat_027":"kit","pat_033":"max"}
RX = {"pat_005","pat_009","pat_012","pat_020"}
SCOPES = {"ram":"sports sports_knee fracture wrist_fracture acute_foot acute_ankle minor",
          "sam":"knee", "kim":"hip hip_replacement knee_replacement existing_kim_knee",
          "ana":"shoulder shoulder_replacement", "ben":"elbow forearm wrist hand finger", "mia":"spine neck back"}
EXCLUDES = {"ram":"hand_fracture finger_fracture", "sam":"knee_replacement new_hip", "ben":"wrist_fracture"}


def check_schedule(d, r, errors):
    failures = defaultdict(set)
    def check(ok, message, item="rules"):
        if not ok:
            failures[message].add(str(item))

    digest = hashlib.sha256(json.dumps(d["patients"],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    print("patients SHA-256:", digest)
    check(digest == (ROOT/"docs/patients.sha256").read_text().strip(), "patients changed")
    teams = {"prov_"+s:["app_"+a for a in pair.split()] for s,pair in PAIRS.items()}
    pairs = {(s,a) for s,apps in teams.items() for a in apps}
    check(r["care_teams"]==teams and len(d["care_teams"])==12 and
          {(t["surgeon_id"],t["app_id"]) for t in d["care_teams"]}==pairs,"APP pair mismatch")
    ids = set(teams) | {a for _,a in pairs}
    locations = {(i,l) for i in ids for l in ("loc_north","loc_south","loc_west")
                 if l!="loc_west" or i=="prov_kim" or i.startswith("app_")}
    check({(i,l) for i,ls in r["provider_locations"].items() for l in ls}==locations and
          Counter((x["provider_id"],x["location_id"]) for x in d.get("provider_locations",[]))==Counter(locations),
          "provider location roster")
    check({p["id"] for p in d["providers"]}==ids,"provider roster")
    for p in d["providers"]:
        i = p["id"]
        name = i.split("_")[1]
        surgeon = i in teams
        rule = r["providers"].get(p["name"],{})
        check(p["role"]==("surgeon" if surgeon else "app") and
              p["name"]==("Dr. " if surgeon else "")+name.title() and
              set(p["scope"])==set(rule.get("scope",[]))==set(SCOPES.get(name,"").split()) and
              set(p["excludes"])==set(rule.get("excludes",[]))==set(EXCLUDES.get(name,"").split()) and
              p["blocked_weekdays"]==rule.get("blocked_weekdays",[])==(["Friday"] if name=="ram" else []),
              "provider rules mismatch",i)
    check(r["age"]["min_age"]==12 and r["age"]["minor_max_age"]==17 and r["age"]["guardian_required_for_minors"]
          and r["age"]["minor_provider"]=="Dr. Ram" and r["age"]["under_12_do_not_book"]
          and r["age"]["under_12_referral_is_nearest_childrens_hospital"],"age policy")
    check(r["arrival_minutes"]==dict(new=20,established=15,south_all=20,imaging_at_clinic=30)
          and r["patient_classification"]==dict(new_if_not_seen_years=3,visit_minutes=dict(new=30,follow_up=15,evaluation=20)),
          "unchanged visit lengths and arrivals")
    check(set(r["emergency_flags"])==set("chest_pain shortness_of_breath uncontrolled_bleeding open_fracture cold_blue_limb loss_of_sensation fever_over_101_with_incision hot_swollen_calf_post_op".split())
          and r["emergency_priority"]=="first, including cold OR blue limb","emergency policy")
    check(set(r["unresolved_scopes"])==set("elbow_fracture forearm_fracture shoulder_fracture long_term_foot long_term_ankle".split())
          and r["minor_app_acute"]==["flag_unknown","offer_dr_ram"]
          and r["open_questions"]["new_hip_under_60"]==dict(current="prov_kim",alternative="prov_ram")
          and r["open_questions"]["unresolved_scopes"]=="flag_unknown","unresolved scope policy")
    check(set(r["closed_dates"])=={"loc_north","loc_south","loc_west"} and
          all(r["locations"][l["name"]]["xray"]==l["has_xray"] for l in d["locations"]), "location rules")
    check(r["timezone"]=="America/New_York" and r["demo_time"]=="2026-12-23T15:00:00-05:00","demo clock")
    check(set(r["acute"]["functional_problems"])==set("cannot_bear_weight cannot_use_arm deformity major_swelling numbness tingling".split())
          and r["acute"]["requires_functional_problem"] and r["acute"]["injury_within_days"]==7
          and not r["acute"]["book_in_advance"] and r["acute"]["release_time"]=="07:30"
          and r["acute"]["exclude_pain_over_weeks"]==6 and r["acute"]["slots_per_app_per_working_day"]==2
          and r["acute"]["ask_injury_source_first"]==["work","personal_injury","car_accident"],"acute policy")
    check(r["reschedule"]["same_provider"] and r["imaging"]["needs_films_west_only"]=="front_desk"
          and r["wrong_surgeon"]==["explain","offer_front_desk"],"location and continuity policy")
    check(set(r["after_hours"]["routine_case_next_business_day"])==set("workers_comp_coordinator personal_injury_intake authorization_specialist front_desk".split())
          and r["after_hours"]["same_queue"] and r["after_hours"]["live"]==["nurse_triage"],"after hours policy")
    sym = r["symptoms"]
    check(sym["priority"]==["emergency","post_op","new_injury","unknown_post_op_ask_first","ask_worsening_or_cannot_wait"]
          and sym["worsening_or_cannot_wait"]==dict(decision="case",urgency="urgent",queue_id="provider_staff",any_hour=True,offer_regular=False,unknown_provider_id=None)
          and sym["stable_or_mild_or_long_standing"]=="offer next regular visit with scope-matched surgeon and mention any booking for this problem"
          and sym["new_injury"]=="ask injury source and apply acute criteria"
          and sym["unknown_post_op"]=="ask before worsening question"
          and not r["post_op"]["book_routine"] and not r["post_op"]["reassure"] and "cold_blue_limb" in r["emergency_flags"]
          and all(r["post_op"][k] for k in ("any_hour","any_facility","any_concern"))
          and r["post_op"]["window_days"]==90 and r["post_op"]["route"]=="transfer:nurse_triage","symptom policy")
    start = date(2026,12,23)
    end = date(2027,1,15)
    crew = set("prov_ram prov_ben app_dan app_sue app_gus app_lou".split())
    check(r["skeleton_crew"]==dict(location_id="loc_south",start="2026-12-28",end="2026-12-31",providers="prov_ram prov_ben app_dan app_sue app_gus app_lou".split()),"skeleton roster")
    dates = [start+timedelta(days=n) for n in range((end-start).days+1)]
    for loc,days in r["closed_dates"].items():
        check(set(days)=={str(day) for day in dates if "2026-12-25"<=str(day)<="2027-01-01" and
                          (loc!="loc_south" or day.day in (25,1))},"closure dates",loc)
    slots = {x["id"]:x for x in d["slots"]}
    daily = defaultdict(list)
    for sid,s in slots.items():
        t,u = map(datetime.fromisoformat,(s["starts_at"],s["ends_at"]))
        day,i,l = t.date(),s["provider_id"],s["location_id"]
        if day<start:
            continue
        daily[i,day].append((t,u,s))
        check((i,l) in locations,"invalid provider location",sid)
        check(day<=end and str(day) not in r["closed_dates"].get(l,[]) and
              (not "2026-12-28"<=str(day)<="2026-12-31" or i in crew and l=="loc_south"),"closed or skeleton conflict",sid)
        kind = s["slot_type"]
        check(kind=="routine" if i in teams else kind in ("acute","follow_up") and
              u-t==timedelta(minutes=30 if kind=="acute" else 15),"wrong slot role or duration",sid)
    for i in sorted(ids):
        for day in dates:
            if day.weekday()>=5 or day==date(2026,12,25) or day==date(2027,1,1) or (i=="prov_ram" and day.weekday()==4):
                continue
            if "2026-12-28"<=str(day)<="2026-12-31" and i not in crew:
                continue
            rows = sorted(daily[i,day],key=lambda row:row[0])
            key = f"{i}@{day}"
            check(bool(rows),"missing working day",key)
            check(len({s["location_id"] for _,_,s in rows})<=1,"multiple sites per day",key)
            check(all(a[1]<=b[0] for a,b in zip(rows,rows[1:])),"overlap",key)
            if i in teams:
                continue
            check(Counter(s["slot_type"] for _,_,s in rows)=={"acute":2,"follow_up":2},"APP quota",key)
            if day==start:
                acute = [(t.strftime("%H:%M"),s) for t,_,s in rows if s["slot_type"]=="acute"]
                check([h for h,s in acute]==["15:30","16:00"] and all(
                    (s["status"]=="open" and s["location_id"]=="loc_south") if i=="app_dan" and h=="16:00"
                    else (s["status"]=="blocked" and s["block_reason"]=="already taken") for h,s in acute),"demo availability",i)

    baseline = json.loads((ROOT/"docs/original_visits.json").read_text())
    visits = {a["id"]:a for a in d["appointments"]}
    moved = {f"appt_{n:03d}" for n in (1,3,4,5,10,11,13,14)}
    films = {f"appt_{n:03d}" for n in (1,3,10,12,14)}
    for aid,(pid,i,sid,l,at) in baseline.items():
        a = visits.get(aid,{})
        check(a.get("patient_id")==pid and a.get("provider_id")==i,"missing or reassigned appointment",aid)
        if not a: continue
        slot = slots.get(a["slot_id"],{})
        check(a.get("visit_mode")=="in_person" and (a["status"]=="booked")==(at[:10]>=str(start)),"seed appointment mode or status",aid)
        if aid in moved:
            check(a["slot_id"]!=sid and (a["location_id"]==l if (i,l) in locations else a["location_id"] in ("loc_north","loc_south"))
                  and (aid in ("appt_001","appt_003") or slot.get("starts_at","")>="2027-01-04"),"required move",aid)
        else:
            check((a["slot_id"],a["location_id"],slot.get("starts_at"))==(sid,l,at),"unexpected move",aid)
    history = defaultdict(list)
    for aid,a in visits.items():
        s = slots.get(a["slot_id"])
        if not s: continue
        day = date.fromisoformat(s["starts_at"][:10])
        check(datetime.fromisoformat(s["ends_at"])-datetime.fromisoformat(s["starts_at"])>=timedelta(minutes=r["patient_classification"]["visit_minutes"][a["visit_type"]]),"short slot",aid)
        if a["status"]=="completed":
            history[a["patient_id"]].append((day,a["provider_id"],a["visit_type"],a["body_part"]))
        if day<start: continue
        usable = any(img["patient_id"]==a["patient_id"] and img["body_part"]==a["body_part"] and
                     day.replace(year=day.year-1).isoformat()<=img["imaging_date"]<=str(start) for img in d["imaging_records"])
        needs = a["visit_type"]=="new" and not usable
        check(not needs or a["location_id"]!="loc_west","West without films",aid)
        check(a["arrival_minutes"]==(30 if needs or aid in films else 20 if a["location_id"]=="loc_south" or a["visit_type"]=="new" else 15),"arrival mismatch",aid)
    check(set(PRIOR)<=set(history),"missing continuity patient")
    check(len(visits)==len(baseline)+12,"unexpected visit count")
    expected = []
    for pid,rows in history.items():
        rows.sort()
        last,surgeon,kind,part = rows[-1]
        app = "app_"+PRIOR[pid] if pid in PRIOR else None
        if app:
            check(len(rows)==3 and [x[1:] for x in rows]==[(surgeon,"new",part),(app,"follow_up",part),(surgeon,"follow_up",part)]
                  and all(abs((last-x[0]).days-gap)<=4 for x,gap in zip(rows,[60,30])) and all(x[0].weekday()<5 for x in rows),"prior APP history",pid)
        check(surgeon in teams and (not app or app in teams[surgeon]),"continuity team",pid)
        expected.append((pid,None if part=="fracture" else part,"fracture" if part=="fracture" else None,surgeon,app))
    check(Counter(expected)==Counter((p["patient_id"],p["body_region"],p["injury_type"],p["treating_surgeon_id"],p["last_app_id"]) for p in d.get("care_problems",[])),"care problems")
    for aid,a in visits.items():
        if a["status"]!="booked":
            continue
        pid = a["patient_id"]
        part = a["body_part"]
        surgeon = a["provider_id"]
        provider = next((p for p in d["providers"] if p["id"]==surgeon),None)
        minor = next((p["age_years"]<18 for p in d["patients"] if p["id"]==pid),False)
        continuing_knee = part=="knee" and surgeon=="prov_kim" and any(
            x[1]=="prov_kim" and x[3]=="knee" for x in history.get(pid,[]))
        check(provider and ((minor and surgeon=="prov_ram") or continuing_knee or
              (part in provider["scope"] and part not in provider["excludes"])),"booking scope",aid)
    meds = {(p["id"],m["name"]):p["last_provider_id"] if p["id"] in RX else None for p in d["patients"] for m in p["medicines"]}
    check(Counter((pid,m,i) for (pid,m),i in meds.items())==Counter((x["patient_id"],x["medicine_name"],x["prescriber_id"]) for x in d.get("prescriptions",[])),"prescriptions")
    for c in d["cases"]:
        check({"provider_id","location_id","due_date","is_legal_request"}<=set(c)
              and (not c.get("provider_id") or c["provider_id"] in ids)
              and (not c.get("location_id") or c["location_id"] in r["closed_dates"])
              and isinstance(c.get("is_legal_request"),bool),"case fields",c["id"])
        if c["case_type"]=="refill":
            check(c.get("provider_id")==meds.get((c["patient_id"],c["medicine_name"])),"refill provider",c["id"])
    check(any((x["patient_id"],x["provider_id"],x["surgery_type"],x["surgery_date"])==("pat_022","prov_kim","hip_replacement","2026-12-24") for x in d["surgeries"]),"planned surgery")
    for reason,items in failures.items():
        errors.append(f"{reason} ({len(items)}): "+", ".join(sorted(items)[:8]))
