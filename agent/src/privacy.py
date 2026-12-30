"""Local masking for the fictional US clinic. Never log the original message."""
import re


# Dates need context. A surgery on 04/12/1986 is not a date of birth.
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = (rf"(?:\d{{4}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}"
         rf"|{_MONTH}\s+{_DAY},?\s+\d{{2,4}}|{_DAY}\s+{_MONTH},?\s+\d{{2,4}}|\d{{8}})")
_BIRTH = r"(?:d\.?o\.?b\.?|date of birth|birth\s*date|birthday|born)"
_DOB = re.compile(rf"\b{_BIRTH}\s*(?:is|was|on|of)?\s*[:=,-]?\s*({_DATE})\b", re.I)
_DOB_AFTER = re.compile(rf"\b({_DATE})\s+(?:(?:is|was)\s+(?:my |his |her )?|\(){_BIRTH}\b", re.I)
_PHONE = re.compile(
    r"(?<!\w)(?:(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?)?\d{3}[ .-]?\d{4}"
    r"(?:,?\s*(?:ext\.?|x)\s*\d+)?(?!\w)", re.I)
_CHART = re.compile(r"\b(?:pat|cc)[ _#-]*\d{3,}\b", re.I)
_MEMBER = re.compile(r"\bFAKE[-_ ](?:POL|[A-F])[-_ ]\d+\b", re.I)
_LABEL = re.compile(
    r"\b(?:(?:patient|clinic|chart|medical record)\s*(?:id|number|no\.?|#)"
    r"|(?:insurance(?:\s+member)?|policy|member|subscriber|mrn|id)(?:\s*(?:id|number|no\.?))?)"
    r"\s*(?:is\s+)?[:=#-]?\s*"
    r"(?P<number>(?:[a-z]{1,6}[ -])?\d{2,}(?:[ .-]\d+)+|"
    r"(?=[a-z0-9_-]*\d)[a-z0-9][a-z0-9_-]{2,})\b", re.I)
_STREET = (r"(?:street|st|avenue|ave|road|rd|lane|ln|drive|dr|boulevard|blvd|court|ct|way|"
           r"place|pl|terrace|ter|circle|cir|parkway|pkwy|highway|hwy|walk|trail|trl|square|sq)")
# Street words such as "walk", "way" and "drive" are also everyday words, so a
# street match alone is not enough. A candidate is masked only with evidence:
# a cue before it, a unit or city/state/ZIP after it, a PO Box, or a street
# name written in capitals. Clinical text is left alone when unsure.
_UNIT = r"(?:,?\s*(?:apt\.?|apartment|unit|suite|ste\.?|#)\s*#?[\w-]+)"
_PLACE = (r"(?:,?\s+[a-z .'-]+?,?\s+[a-z]{2}\s+\d{5}(?:-\d{4})?"  # city, state ZIP
          r"|,?\s+[a-z]{2}\s+\d{5}(?:-\d{4})?"                     # state ZIP
          r"|,?\s+\d{5}(?:-\d{4})?"                                # ZIP
          r"|,\s+[a-z .'-]+,\s*(?-i:[A-Z]{2})\b"                   # city, STATE (capitals, no ZIP)
          # A capitalized city alone must end the sentence: "Larkhaven." yes, "Cannot breathe" no.
          r"|,\s+(?-i:[A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+)*)(?=\s*(?:$|[.;!?,)\n])))")
_ADDRESS = re.compile(
    rf"(?<![\w/.-])(?:(?P<pobox>p\.?\s*o\.?\s*box\s+\d+)"
    rf"|\d{{1,6}}[a-z]?\s+(?P<name>(?:(?!\d+\b)[\w.'-]+\s+){{1,6}}?){_STREET}\b\.?)"
    rf"(?P<tail>(?P<unit>{_UNIT})?(?P<place>{_PLACE})?)", re.I)
_ADDRESS_CUE = re.compile(
    r"(?:\b(?:lives?|living|reside|resides)\s+at|\baddress(?:\s+is)?\s*[:=-]?"
    r"|\bmoved\s+to|\b(?:send|mail)\s+(?:it|them|this|that|everything|mail)\s+to"
    r"|\bmail\s+to)\s*$", re.I)
# Ordinary sentence words never appear in a street name without a cue.
_NOT_STREET_NAME = {
    "i", "me", "my", "it", "its", "it's", "the", "a", "an", "and", "or", "but", "so",
    "on", "in", "at", "to", "of", "for", "from", "with", "into", "over", "after",
    "before", "since", "when", "while", "ago", "now", "then", "still", "just", "very",
    "was", "is", "am", "are", "be", "been", "had", "have", "has", "can", "can't",
    "cannot", "not", "no", "this", "that", "he", "she", "they", "we", "you", "his",
    "her", "their", "our", "your", "hour", "hours", "day", "days", "week", "weeks",
    "month", "months", "year", "years", "minute", "minutes", "min", "mins",
}

# Symptom and everyday words are never part of a city name. If the text after a
# street holds one, only the street is masked and the rest is kept word for word.
_NOT_CITY = _NOT_STREET_NAME | {
    "im", "i'm", "ok", "okay", "yes", "hi", "hello", "thanks", "thank", "please", "help",
    "also", "need", "needs", "want", "feel", "feeling", "having", "unable", "cant", "right",
    "today", "tonight", "yesterday", "tomorrow", "urgent", "emergency", "severe", "sharp",
    "chest", "pain", "pains", "pressure", "tight", "tightness", "breathe", "breathing", "breath",
    "short", "shortness", "bleeding", "blood", "bleed", "hurt", "hurts", "hurting", "ache",
    "aches", "aching", "sore", "swollen", "swelling", "numb", "numbness", "weak", "weakness",
    "dizzy", "faint", "fainted", "passed", "collapsed", "unconscious", "confused", "slurred",
    "stroke", "heart", "attack", "seizure", "fever", "vomiting", "broken", "fracture",
    "fractured", "fell", "fall", "injured", "injury", "head", "face", "arm", "arms", "leg",
    "legs", "knee", "knees", "back", "hip", "shoulder", "wrist", "ankle", "neck", "foot",
    "feet", "hand", "hands", "calf", "doctor", "dr", "appointment", "book", "cancel",
    "reschedule", "refill", "surgery",
}


def _mask_address(match):
    place = match["place"] or ""
    kept = ""
    if any(word.strip(".,'!?;:") in _NOT_CITY for word in place.lower().split()):
        kept = place                      # not a city: leave it exactly as written
    tail = match["unit"] or "" if kept else match["tail"]
    if match["pobox"] or _ADDRESS_CUE.search(match.string[:match.start()]):
        return "[ADDRESS]" + kept
    words = match["name"].split()
    if any(word.lower().strip(".,'") in _NOT_STREET_NAME for word in words):
        return match.group()
    capitalized = all(word[0].isupper() or word[0].isdigit() for word in words)
    if tail.strip(" ,") or capitalized:
        return "[ADDRESS]" + kept
    return match.group()


def mask_text(text: str, *, birth_date_answer=False) -> str:
    """Mask labeled birth dates or a direct answer to a birth-date question."""
    if birth_date_answer:
        text = re.sub(rf"^\s*{_DATE}\b", "[DOB]", text, flags=re.I)
    text = _DOB.sub(lambda m: m.group().replace(m[1], "[DOB]"), text)
    text = _DOB_AFTER.sub(lambda m: m.group().replace(m[1], "[DOB]"), text)
    text = _ADDRESS.sub(_mask_address, text)
    text = _CHART.sub("[ID]", text)
    text = _MEMBER.sub("[MEMBER]", text)
    text = _LABEL.sub(lambda m: m.group()[:m.start("number") - m.start()] + "[ID]", text)
    return _PHONE.sub("[PHONE]", text)


def mask_context(value, key=""):
    """Also protect sensitive fields and free text nested in the turn context."""
    if value is None:
        return None
    if key.lower() in {
        "phone", "phone_number", "address", "street_address", "date_of_birth", "dob",
        "birth_date", "patient_id", "guardian_id", "guardian_patient_id", "clinic_id",
        "insurance_id", "member_id", "member_number", "policy_id", "insurance_member_number",
        "guardian_dob", "birthdate", "insurance_member_id", "policy_number",
    }:
        return "[MASKED]"
    if isinstance(value, dict):
        return {mask_text(k): mask_context(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_context(v) for v in value]
    if isinstance(value, str):
        return mask_text(value)
    return value
