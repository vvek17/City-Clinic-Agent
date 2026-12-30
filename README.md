# City Clinic Agent

Two versions of a fictional orthopedic clinic receptionist.

| Folder | What's inside |
| --- | --- |
| [agent/](agent/) | Current app with a React website, FastAPI backend, LangChain tools, LangGraph routing and PostgreSQL. |
| [baseline/](baseline/) | Original Python terminal app with direct OpenAI calls and a hand-written conversation loop. |

## Start with the agent

[Run the demo](agent/README.md#try-the-website-locally) · [See the workflow](agent/workflow/clinic_langgraph/README.md) · [Explore the tools](agent/workflow/clinic_langchain/tools.py)

The live website uses LangGraph to choose the next step. LangChain extracts facts and exposes tools. Python checks safety, verifies identity and asks for confirmation before saving changes.

Use fictional data only. This demo is unsuitable for real patient care.
