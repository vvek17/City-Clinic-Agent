# City Clinic Router | LangGraph workflow

Each patient message starts a new trip through the graph. The conversation keeps its memory between messages. The graph ends as soon as a step produces a reply.

## Two paths from the live website check

| Message | Steps that ran |
| --- | --- |
| Emergency | Self-harm check → Local emergency check → Emergency reply |
| Confirmation of an offered time | Self-harm check → Local emergency check → Quick answer |

The confirmation uses the offer already in memory. Python rechecks the appointment before saving it.

## All routes

Solid arrows always lead to the next step. Dotted arrows show choices. Each box includes the function name from [graph.py](graph.py).

```mermaid
flowchart TD
    __start__(["Patient message"])
    self_harm["Check for self-harm<br/>self_harm"]
    local_emergency["Check for emergency signs<br/>local_emergency"]
    quick_answer["Can Python answer directly?<br/>quick_answer"]
    extract["Extract facts with AI<br/>extract"]
    check_quotes["Check quotes against masked text<br/>check_quotes"]
    ai_found_danger["Review urgent signs<br/>ai_found_danger"]
    routine["Continue clinic workflow<br/>routine"]
    crisis_support["Give crisis support<br/>crisis_support"]
    emergency_mode["Repeat emergency guidance<br/>emergency_mode"]
    crisis_check_answer["Process crisis answer<br/>crisis_check_answer"]
    ask_crisis_check["Ask a crisis question<br/>ask_crisis_check"]
    emergency["Give emergency guidance<br/>emergency"]
    urgent_check_answer["Process urgent answer<br/>urgent_check_answer"]
    __end__(["Return reply"])
    __start__ --> self_harm
    ai_found_danger -.->|Safety reply or question| __end__
    ai_found_danger -.->|Clear| routine
    check_quotes --> ai_found_danger
    extract -.->|Fallback or urgent question| __end__
    extract -.->|Success| check_quotes
    local_emergency -.->|Immediate danger| emergency
    local_emergency -.->|Possible danger| extract
    local_emergency -.->|No sign| quick_answer
    local_emergency -.->|Answer pending| urgent_check_answer
    quick_answer -.->|Yes| __end__
    quick_answer -.->|No| extract
    self_harm -.->|Unclear| ask_crisis_check
    self_harm -.->|Answer pending| crisis_check_answer
    self_harm -.->|Crisis| crisis_support
    self_harm -.->|Already in emergency mode| emergency_mode
    self_harm -.->|Continue| local_emergency
    ask_crisis_check --> __end__
    crisis_check_answer --> __end__
    crisis_support --> __end__
    emergency --> __end__
    emergency_mode --> __end__
    routine --> __end__
    urgent_check_answer --> __end__
    classDef base fill:#eff6ff,stroke:#2563eb,color:#172554
    classDef stop fill:#fff1f2,stroke:#be123c,color:#881337
    classDef review fill:#fffbeb,stroke:#b45309,color:#78350f
    classDef terminal fill:#115e59,stroke:#134e4a,color:#ffffff
    class self_harm,local_emergency,quick_answer,extract,check_quotes,ai_found_danger,routine base
    class emergency,emergency_mode,crisis_support stop
    class urgent_check_answer,crisis_check_answer,ask_crisis_check review
    class __start__,__end__ terminal
```

## What happens inside routine

The [conversation](../../src/conversation.py) checks which patient and request to handle. It can ask a follow-up question, request verification, or use the [clinic rules](../../src/rule_engine.py) and [tools](../clinic_langchain/tools.py). These operations happen inside the clinic workflow. They do not each have a separate graph node.

To follow a real message on the website, open **Debug** and look for `last_message_graph_path`. It lists the nodes that ran for that message.

This diagram uses the nodes and edges from the compiled `TURN_GRAPH`. The descriptions and route labels are written in plain English.
