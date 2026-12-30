"""LangChain alternative for the terminal's fact extraction step."""
from langchain_openai import ChatOpenAI
from openai import OpenAIError

from src.extraction_schema import TurnExtraction
from src.openai_extractor import MODEL
from src.prompt_builder import Prompt

from workflow.clinic_langchain.tools import READ_TASKS, create_tools, execute_tool


# LangChain helps turn a caller's words into facts. Python applies the clinic
# rules, decides what to do next and chooses a prewritten reply.
def make_extractor():
    # 1. Set up the OpenAI connection once for this chat.
    # store=False asks OpenAI not to save the response for later retrieval.
    # We set an 8-second timeout. Conversation handles the one allowed retry.
    model = ChatOpenAI(model=MODEL, use_responses_api=True, store=False,
                       timeout=8, max_retries=0)

    # 2. TurnExtraction defines the fields we expect in the answer.
    # For example, "my right knee hurts" gives us a body part and a side.
    # We keep the original response too, so we can check whether it finished.
    chain = model.with_structured_output(
        TurnExtraction, method="json_schema", strict=True, include_raw=True
    )

    def extract(prompt: Prompt) -> TurnExtraction:
        # 3. invoke() runs the chain. This is where the API call happens.
        # The developer message explains which facts to extract.
        # The user message contains the masked text and conversation context.
        try:
            result = chain.invoke([
                ("developer", prompt.developer_message),
                ("user", prompt.user_message),
            ])
        except OpenAIError as error:
            # Signal a failure so Conversation can retry or use its fallback reply.
            raise RuntimeError("OpenAI extraction failed.") from error

        # 4. Only pass facts to the clinic if the response finished and
        # LangChain could read it as a valid TurnExtraction object.
        if result["raw"].response_metadata.get("status") != "completed" or result["parsed"] is None:
            raise RuntimeError("No complete extraction was returned.")
        return result["parsed"]

    # 5. Give Conversation the function itself. It can call extract(prompt)
    # whenever it needs facts from a new message, reusing the same chain.
    return extract

# Bind only read tools. Case creation stays inside the clinic.
def create_tool_model(clinic):
    model = ChatOpenAI(model=MODEL, use_responses_api=True, store=False,
                       timeout=8, max_retries=0)
    return model.bind_tools(create_tools(clinic), parallel_tool_calls=False)


def select_tool(model_with_tools, masked_message):
    try:
        response = model_with_tools.invoke(masked_message)
    except (OpenAIError, ValueError, TimeoutError, RuntimeError):
        return []
    metadata = getattr(response, "response_metadata", None)
    if not isinstance(metadata, dict) or metadata.get("status") != "completed":
        return []
    if getattr(response, "invalid_tool_calls", None):
        return []
    return getattr(response, "tool_calls", [])


def run_agent(clinic, model_with_tools, action, *, slot_search=None):
    # Use the task identified by extraction, even after an identity check.
    # Never send the caller's identity, search filters or results to the model.
    if action not in READ_TASKS or not clinic.patient_id:
        return None
    requested = select_tool(model_with_tools, READ_TASKS[action])
    return execute_tool(clinic, requested, action=action, slot_search=slot_search)


def make_read_tool(clinic):
    # Reuse one model for all four read-only tools in this session.
    model = create_tool_model(clinic)

    def read(action, *, slot_search=None):
        return run_agent(clinic, model, action, slot_search=slot_search)

    return read


def make_appointment_tool(clinic):
    # Keep the original appointment-only interface for existing callers.
    read = make_read_tool(clinic)
    return lambda: read("list_appointments")
