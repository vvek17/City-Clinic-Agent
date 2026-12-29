"""Prepare the two parts of Prompt 1 locally. No network calls."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .privacy import mask_context, mask_text
from .rule_engine import RuleEngine

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
DEVELOPER_MESSAGE = (PROMPTS / "turn_extraction.txt").read_text(encoding="utf-8")
TEMPLATE = (PROMPTS / "turn_message.txt").read_text(encoding="utf-8")
PLACEHOLDER = re.compile(r"{{([A-Z_]+)}}")


@dataclass(frozen=True)
class Prompt:
    developer_message: str
    user_message: str
    masked_message: str  # Compare extracted quotes with this exact text.


def build_prompt(caller_message: str, session_context=None) -> Prompt:
    context = mask_context(session_context or {})
    question = context.get("pending_question")
    field = question.get("field") if isinstance(question, dict) else question
    masked = mask_text(caller_message, birth_date_answer=field in ("dob", "date_of_birth", "birth_date"))
    now = RuleEngine().clock()
    values = {
        "CLINIC_NOW_JSON": now.strftime("%A %Y-%m-%d %H:%M ") + str(now.tzinfo),
        "KNOWN_PEOPLE_JSON": context.get("known_people", []),
        "KNOWN_FACTS_JSON": context.get("known_facts", {}),
        "LAST_REFS_JSON": context.get("last_mentioned_refs", []),
        "PENDING_QUESTION_JSON_OR_NULL": question,
        "PENDING_PROPOSAL_JSON_OR_NULL": context.get("pending_proposal"),
        "OPTIONS_JSON": context.get("options_shown", []),
        "CALLER_TEXT_JSON_STRING": masked,
    }

    def replace(match):
        return json.dumps(values[match[1]], allow_nan=False).replace("<", "\\u003c")

    # Only scan the original template. Caller text can contain {{OPTIONS_JSON}}.
    return Prompt(DEVELOPER_MESSAGE, PLACEHOLDER.sub(replace, TEMPLATE), masked)
