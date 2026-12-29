"""Session memory for one terminal session. Facts only, kept by person and problem.
No chat transcript and no identity details are stored here."""
from dataclasses import dataclass, field
from typing import Optional

from .extraction_schema import TurnExtraction

EMPTY = (None, "not_stated", "not_answered", "")
KINDS = {"people": "p", "concerns": "c", "surgeries": "s", "requests": "r"}


def _empty(value):
    return value in EMPTY or value == []


@dataclass
class MergeResult:
    changed: bool = False
    corrections: list = field(default_factory=list)  # (ref, field, new value)
    conflicts: list = field(default_factory=list)    # (ref, field, old value, new value)
    new_requests: list = field(default_factory=list)


@dataclass
class SessionMemory:
    people: dict = field(default_factory=lambda: {"caller": {"relationship": "self", "stated_age": None}})
    concerns: dict = field(default_factory=dict)     # "c1": Concern fields, one person each
    surgeries: dict = field(default_factory=dict)    # "s1": Surgery fields, one person each
    requests: dict = field(default_factory=dict)     # "r1": RequestItem fields
    request_state: dict = field(default_factory=dict)  # "r1": open, done or withdrawn
    quotes: dict = field(default_factory=dict)       # ref: validated quotes, used as evidence
    answers: dict = field(default_factory=dict)      # ref or person: direct replies to questions
    active_request: Optional[str] = None
    pending_question: Optional[dict] = None          # {"field", "text", "person_ref"}
    proposal: Optional[dict] = None                  # what the caller was shown and may confirm
    options_shown: list = field(default_factory=list)
    last_refs: list = field(default_factory=list)
    verified_ref: Optional[str] = None               # the person Clinic is signed in as
    awaiting_identity: Optional[str] = None
    waiting_actions: list = field(default_factory=list)
    injury_asked: set = field(default_factory=set)
    offered_concerns: set = field(default_factory=set)  # problems already offered a visit
    unclear_dates: dict = field(default_factory=dict)
    emergency: bool = False
    emergency_reply: Optional[str] = None           # repeated while in emergency mode
    failures: int = 0
    parked: Optional[tuple] = None                   # a validated turn waiting on a safety answer
    counters: dict = field(default_factory=lambda: dict.fromkeys(KINDS.values(), 0))

    # Python assigns permanent refs. Unknown refs are rejected.
    def _ref(self, kind, ref, refs, table):
        if ref in refs:
            return refs[ref]
        if ref.startswith("new_"):
            self.counters[kind] += 1
            refs[ref] = f"{kind}{self.counters[kind]}"
            return refs[ref]
        return ref if ref in table else None

    def merge(self, turn: TurnExtraction, *, allow_change=False) -> MergeResult:
        out = MergeResult()
        refs = {"caller": "caller"}
        corrections = {(c.ref, c.field) for c in turn.corrections}
        for person in turn.people:
            ref = self._ref("p", person.ref, refs, self.people)
            if ref:
                record = self.people.setdefault(ref, {"relationship": "unknown", "stated_age": None})
                for key in ("relationship", "stated_age"):
                    value = getattr(person, key)
                    if not _empty(value) and value != "unknown":
                        record[key] = value
        for table_name in ("concerns", "surgeries", "requests"):
            table = getattr(self, table_name)
            for item in getattr(turn, table_name):
                ref = self._ref(KINDS[table_name], item.ref, refs, table)
                person = refs.get(item.person_ref, item.person_ref if item.person_ref in self.people else None)
                if not ref or not person:
                    continue
                data = item.model_dump(exclude={"ref", "quote"})
                data["person_ref"] = person
                if table_name == "requests" and data["concern_ref"]:
                    data["concern_ref"] = refs.get(data["concern_ref"], data["concern_ref"])
                new = ref not in table
                if new:
                    table[ref] = dict(data)
                record = table[ref]
                for key, value in ([] if new else data.items()):
                    old = record.get(key)
                    if _empty(value) or old == value:
                        continue
                    # Filling in an unknown or uncertain answer is not a conflict.
                    allowed = (_empty(old) or old == "uncertain" or (ref, key) in corrections
                               or (item.ref, key) in corrections
                               or (table_name == "requests" and (allow_change or value == "withdrawn")))
                    if allowed:
                        record[key] = value
                        out.changed = True
                        if not new and not _empty(old) and old != "uncertain":
                            out.corrections.append((ref, key, value))
                    else:
                        out.conflicts.append((ref, key, old, value))
                self.quotes.setdefault(ref, []).append(item.quote)
                if new:
                    out.changed = True
                    if table_name == "requests":
                        self.request_state[ref] = "open"
                        out.new_requests.append(ref)
                if table_name == "requests" and record.get("status") == "withdrawn":
                    self.request_state[ref] = "withdrawn"
                self.last_refs = [ref] + [r for r in self.last_refs if r != ref][:4]
        return out

    def view(self, person_ref: str):
        """A TurnExtraction of this person's known facts, plus the quotes that back them."""
        def mine(table):
            return {ref: item for ref, item in table.items() if item.get("person_ref") == person_ref}
        concerns = mine(self.concerns)
        surgeries = mine(self.surgeries)
        requests = {ref: item for ref, item in mine(self.requests).items()
                    if self.request_state.get(ref) == "open"}
        evidence = []

        def items(table):
            built = []
            for ref, item in table.items():
                quote = self.quotes[ref][0]
                evidence.append(quote)
                built.append({**item, "ref": ref, "quote": quote})
            return built

        turn = TurnExtraction(urgent_signs=[], people=[], concerns=items(concerns),
                              surgeries=items(surgeries), requests=items(requests),
                              conversation_actions=[], pending_answer="not_answered",
                              proposal_reply="none", selected_option=None, corrections=[],
                              boundary_flags=[], unclear=[])
        return turn, "\n".join(evidence)

    def next_request(self) -> Optional[str]:
        if self.active_request and self.request_state.get(self.active_request) == "open":
            return self.active_request
        for ref in self.requests:
            if self.request_state.get(ref) == "open":
                self.active_request = ref
                return ref
        self.active_request = None
        return None

    def finish_request(self, ref, state="done"):
        if ref:
            self.request_state[ref] = state
        if self.active_request == ref:
            self.active_request = None

    def forget_person(self, person_ref: str):
        """Delete a previous patient's facts. Other people's waiting requests stay."""
        for table in (self.concerns, self.surgeries, self.requests):
            for ref in [r for r, item in table.items() if item.get("person_ref") == person_ref]:
                table.pop(ref)
                self.quotes.pop(ref, None)
                self.answers.pop(ref, None)
                self.request_state.pop(ref, None)
                self.unclear_dates.pop(ref, None)
        self.answers.pop(person_ref, None)
        self.injury_asked.discard(person_ref)
        self.offered_concerns &= set(self.concerns)
        if person_ref != "caller":
            self.people.pop(person_ref, None)
        self.last_refs = [r for r in self.last_refs if r in self.concerns or r in self.surgeries
                          or r in self.requests]

    def clear_offer(self):
        self.proposal = None
        self.options_shown = []

    def context(self) -> dict:
        """JSON-safe summary for the prompt. No names, IDs, dates of birth or chart data."""
        def when(value):
            return value["words"] if isinstance(value, dict) else value

        facts = {}
        for table in (self.concerns, self.surgeries, self.requests):
            for ref, item in table.items():
                if table is self.requests and self.request_state.get(ref) != "open":
                    continue
                facts[ref] = {key: when(value) for key, value in item.items()
                              if not _empty(value) and key not in ("quote",)}
        proposal = None
        if self.proposal:
            proposal = {"kind": self.proposal["kind"], "summary": self.proposal.get("summary")}
        return {
            "known_people": [{"ref": ref, **data} for ref, data in self.people.items()],
            "known_facts": facts,
            "last_mentioned_refs": list(self.last_refs),
            "pending_question": ({"field": self.pending_question["field"], "text": self.pending_question["text"]}
                                 if self.pending_question else None),
            "pending_proposal": proposal,
            "options_shown": [option["label"] for option in self.options_shown],
        }
