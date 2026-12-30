"""Phase 3: one caller message as a LangGraph workflow.

Each node is one step of Conversation.handle, in the same order, calling the same Python code.
LangGraph decides which step runs next using the routing functions below; Python still makes
every clinic decision and writes every reply. The safety steps always come first:

    self-harm check -> emergency mode -> local emergency check -> quick local answer
    -> AI extraction -> quote check -> AI-found danger -> routine clinic step

Nothing here sends anything new to the model. Identity, confirmation and saving are unchanged.
"""
from typing import Any, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from src import replies as R
from src.adapter import validate_quotes
from src.conversation import Conversation, _local_signs, self_harm_check
from src.prompt_builder import build_prompt

#Holds information for the current message.
class TurnState(TypedDict, total=False):
    message: str
    crisis_cleared: bool
    crisis: str                  # "crisis", "check" or "none"
    level: str                   # local emergency level: "emergency_now", "must_check" or "none"
    signs: List[str]
    prompt: Any                  # masked prompt sent to the model
    turn: Any                    # TurnExtraction after the quote check
    failed: list                 # urgent signs whose quotes failed the check
    reply: Optional[str]         # set by the step that answers; the graph then ends


def _chat(config) -> Conversation:
    return config["configurable"]["conversation"]


def _done(state):
    return END if state.get("reply") is not None else None


# ----- nodes: each returns only what it changes ----------------------------------------
def self_harm(state, config):
    crisis = "none" if state.get("crisis_cleared") else self_harm_check(state["message"])
    return {"crisis": crisis}


def crisis_support(state, config):
    return {"reply": _chat(config)._crisis()}


def emergency_mode(state, config):
    m = _chat(config).memory
    return {"reply": m.emergency_reply or R.EMERGENCY}


def crisis_check_answer(state, config):
    return {"reply": _chat(config)._answer_crisis_check(state["message"])}


def ask_crisis_check(state, config):
    chat = _chat(config)
    chat._drop_offer()
    chat.memory.pending_question = {"field": "crisis_check", "text": R.SELF_HARM_CHECK,
                                    "person_ref": "caller", "message": state["message"]}
    return {"reply": R.SELF_HARM_CHECK}


def local_emergency(state, config):
    level, signs = _local_signs(state["message"])
    return {"level": level, "signs": signs}


def emergency(state, config):
    return {"reply": _chat(config)._emergency("caller", state["signs"][0])}


def urgent_check_answer(state, config):
    return {"reply": _chat(config)._answer_urgent_check(state["message"])}


def quick_answer(state, config):
    # An exact yes to the current offer, an option number or a bare yes or no. No model call.
    return {"reply": _chat(config)._local(state["message"])}


def extract(state, config):
    chat = _chat(config)
    m = chat.memory
    prompt = build_prompt(state["message"], m.context())
    turn = chat._extract(prompt)
    if turn is not None:
        m.failures = 0
        return {"prompt": prompt, "turn": turn}
    # One retry already happened inside _extract. Nothing is saved.
    if m.proposal or m.options_shown:
        chat._drop_offer()
    m.failures += 1
    if state["level"] == "must_check":
        return {"reply": chat._ask_urgent([("caller", code) for code in state["signs"]])}
    return {"reply": R.MENU if m.failures >= 2 else R.FALLBACK}


def check_quotes(state, config):
    turn, failed = validate_quotes(state["turn"], state["prompt"].masked_message)
    return {"turn": turn, "failed": failed}


def ai_found_danger(state, config):
    chat = _chat(config)
    turn = state["turn"]
    for item in turn.urgent_signs:
        if item.sign == "other_danger" and item.status in ("current", "uncertain") \
                and self_harm_check(item.quote) != "none":
            return {"reply": chat._crisis()}
        if item.status == "current" or (item.sign == "other_danger" and item.status == "uncertain"):
            return {"reply": chat._emergency(item.person_ref, item.sign)}
    failed = state["failed"]
    checks = list(failed) + [(s.person_ref, s.sign) for s in turn.urgent_signs if s.status == "uncertain"]
    addressed = {s.sign for s in turn.urgent_signs} | {code for _, code in failed}
    checks.extend(("caller", code) for code in state["signs"] if code not in addressed)
    if checks:
        chat.memory.parked = (turn, state["level"])
        return {"reply": chat._ask_urgent(list(dict.fromkeys(checks)))}
    return {}


def routine(state, config):
    return {"reply": _chat(config)._routine(state["turn"], state["level"])}


# ----- routing: which step comes next ---------------------------------------------------
def after_self_harm(state, config):
    m = _chat(config).memory
    if state["crisis"] == "crisis":
        return "crisis_support"
    if m.emergency:
        return "emergency_mode"
    if m.pending_question and m.pending_question["field"] == "crisis_check":
        return "crisis_check_answer"
    if state["crisis"] == "check":
        return "ask_crisis_check"
    return "local_emergency"


def after_local_emergency(state, config):
    m = _chat(config).memory
    if state["level"] == "emergency_now":
        return "emergency"
    if m.pending_question and m.pending_question["field"] == "urgent_check":
        return "urgent_check_answer"
    return "quick_answer" if state["level"] == "none" else "extract"


def build_turn_graph():
    graph = StateGraph(TurnState)
    for node in (self_harm, crisis_support, emergency_mode, crisis_check_answer, ask_crisis_check,
                 local_emergency, emergency, urgent_check_answer, quick_answer, extract,
                 check_quotes, ai_found_danger, routine):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "self_harm")
    graph.add_conditional_edges("self_harm", after_self_harm,
                                ["crisis_support", "emergency_mode", "crisis_check_answer",
                                 "ask_crisis_check", "local_emergency"])
    graph.add_conditional_edges("local_emergency", after_local_emergency,
                                ["emergency", "urgent_check_answer", "quick_answer", "extract"])
    graph.add_conditional_edges("quick_answer", lambda s: _done(s) or "extract", [END, "extract"])
    graph.add_conditional_edges("extract", lambda s: _done(s) or "check_quotes", [END, "check_quotes"])
    graph.add_edge("check_quotes", "ai_found_danger")
    graph.add_conditional_edges("ai_found_danger", lambda s: _done(s) or "routine", [END, "routine"])
    for node in ("crisis_support", "emergency_mode", "crisis_check_answer", "ask_crisis_check",
                 "emergency", "urgent_check_answer", "routine"):
        graph.add_edge(node, END)
    return graph.compile()


TURN_GRAPH = build_turn_graph()

#This function starts the LangGraph workflow whenever a patient sends a message.
def graph_handle(self, message: str, *, crisis_cleared=False) -> str:
    """Same contract as Conversation.handle, run through the LangGraph workflow."""
    steps = [] # remembers which nodes executed.
    reply = None # stores the final response.
    for update in TURN_GRAPH.stream({"message": message, "crisis_cleared": crisis_cleared},
                                    config={"configurable": {"conversation": self}},
                                    stream_mode="updates"):
        for node, change in update.items():
            steps.append(node)
            if change and change.get("reply") is not None:
                reply = change["reply"]
    self.graph_path = steps
    return reply
"""graph_handle() runs the graph, tracks which steps happened and returns the final answer."""


#from src.conversation import Conversation, _local_signs, self_harm_check
#cause of this syntax it already know things in converstaion
'''src/conversation.py
    └── Conversation class
              ↓ import
workflow/clinic_langgraph/graph.py
    └── GraphConversation class
              ↓ inherits
    Existing functions and memory'''
    
class GraphConversation(Conversation):
    """A Conversation whose handle() runs as a LangGraph workflow. Everything else is shared."""

    graph_path: list = []
    handle = graph_handle
    #It can reuse:
    '''- Patient verification
       - Conversation memory
       - Tool execution
       - Registration
       - Clinic rules'''
#This generates a text-based diagram of your LangGraph workflow, which we can display on GitHub.
def mermaid() -> str:
    """The workflow as a Mermaid diagram, for docs."""
    return TURN_GRAPH.get_graph().draw_mermaid()
