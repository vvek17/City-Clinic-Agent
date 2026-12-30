"""Model-selected reads and local, Python-controlled identity and write tools."""
from langchain_core.tools import tool
from langsmith import tracing_context

from src.clinic import Clinic, coverage
from src import registration


# The model gets a short description of the current task, never chart fields.
READ_TASKS = {
    "list_appointments": "List my upcoming appointments.",
    "lookup": "Show my patient profile on file.",
    "insurance": "Check my insurance plan on file and its eligibility.",
    "search_slots": "Find open appointment times for the approved visit.",
}

# A model choice is a suggestion. Python checks it against the current task.
ALLOWED_TOOL = {
    "list_appointments": "get_appointments",
    "lookup": "get_patient_details",
    "insurance": "get_insurance",
    "search_slots": "search_slots",
}


def _run_local(clinic_tool):
    # Keep database results out of LangSmith traces.
    with tracing_context(enabled=False):
        return clinic_tool.invoke({})


class ToolUnavailable(Exception):
    """The model could not select a valid tool for this step."""


def create_tools(clinic, *, slot_search=None):
    @tool
    def get_appointments():
        """List existing upcoming appointments for the verified patient."""
        clinic.require_verified()
        return clinic.appointments()

    # The original appointment-only integration stays available to plain Clinic sessions.
    if not isinstance(clinic, AgentClinic):
        return [get_appointments]

    @tool
    def get_patient_details():
        """Read the verified patient's profile, including their last visit."""
        clinic.require_verified()
        return clinic._patient_details()

    @tool
    def get_insurance():
        """Read the verified patient's insurance plan and eligibility."""
        clinic.require_verified()
        # A missing plan is different from a failed tool selection.
        return {"plan": clinic._insurance()}

    @tool
    def search_slots():
        """Find available times for a new visit or a reschedule."""
        if slot_search is None:
            raise PermissionError("A clinic-approved search is required.")
        clinic.require_verified()
        return slot_search()

    return [get_appointments, get_patient_details, get_insurance, search_slots]


def execute_tool(clinic, requested_tools, *, action="list_appointments", slot_search=None):
    # Reject extra calls, patient IDs, filters and any attempt to write.
    if not isinstance(requested_tools, list) or len(requested_tools) != 1:
        return None
    request = requested_tools[0]
    expected = ALLOWED_TOOL.get(action)
    if not expected or not isinstance(request, dict):
        return None
    if request.get("name") != expected or request.get("args") != {}:
        return None
    if action == "search_slots" and slot_search is None:
        return None
    for item in create_tools(clinic, slot_search=slot_search):
        if item.name == expected:
            return _run_local(item)
    return None


class AgentClinic(Clinic):
    """Select tools for caller requests. Keep internal checks and writes local."""

    def __init__(self, cursor):
        super().__init__(cursor)
        self.read_tool = None
        self._previewing = False

    def lookup_patient(self, person, guardian=None):
        # Identity fields stay in this local function, outside the model's tool list.
        backend = super()

        @tool
        def lookup_patient():
            """Check for an existing patient and verify the linked guardian if required."""
            found = backend.lookup_patient(person, guardian)
            if not found and registration.age_policy(self, person)["decision"] == "minor":
                # A new child needs a verified adult before we collect the rest of the form.
                registration.guardian_details(self, person, guardian)
            return found

        return _run_local(lookup_patient)

    def register_patient(self, form, *, reply):
        # Only the local confirmation prompt supplies this answer.
        if reply != "yes" or self.patient_id:
            raise PermissionError("Registration requires a new patient and explicit confirmation.")

        @tool
        def register_patient():
            """Recheck duplicates and save one confirmed fictional registration."""
            return registration.register(self, form, confirmed=True)

        return _run_local(register_patient)

    def preview(self, intent=None, **answers):
        # Only previews can ask the model. Confirmation rechecks run locally.
        self._previewing = True
        try:
            return super().preview(intent, **answers)
        except ToolUnavailable:
            self.discard_offer()
            return {"decision": "tool_unavailable"}
        finally:
            self._previewing = False

    def _evaluate(self, facts):
        # Let the clinic check safety and age before looking up a plan.
        first = super()._evaluate(facts)
        if facts["intent"] != "insurance" or first.get("missing_field") != "insurance":
            return first
        if self._previewing and self.read_tool:
            result = self.read_tool("insurance")
            if not isinstance(result, dict) or "plan" not in result:
                raise ToolUnavailable
            plan = result["plan"]
        else:
            plan = self._insurance()
        decision = super()._evaluate(dict(facts, insurance=coverage(plan)))
        if decision["decision"] == "answer" and plan:
            decision["plan_name"] = plan["insurance_name"]
        return decision

    def _options(self, plan, facts, old, last_site):
        # Only the rule engine supplies filters. No model-selected patient or date.
        options = super()._options
        if not self._previewing or not self.read_tool:
            return options(plan, facts, old, last_site)
        slots = self.read_tool("search_slots", slot_search=lambda: options(plan, facts, old, last_site))
        if slots is None:
            raise ToolUnavailable
        return slots

    def confirm(self, *, confirmed=False, slot_id=None, reply=None):
        pending = self._pending
        if not pending or pending[2]["decision"] not in ("case", "flag_unknown"):
            return super().confirm(confirmed=confirmed, slot_id=slot_id, reply=reply)
        if reply != "yes" or confirmed is not True or slot_id is not None:
            raise PermissionError("Please confirm the case first.")

        # This write tool is never in the list provided to the model.
        backend = super()

        @tool
        def create_case():
            """Save the confirmed staff request after rechecking the chart and rules."""
            return backend.confirm(confirmed=confirmed, reply=reply)

        return _run_local(create_case)
