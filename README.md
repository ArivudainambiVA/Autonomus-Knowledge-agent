# UDA-Hub: CultPass Support Decision Agent (submission)

UDA-Hub is a multi-agent customer support system built with LangGraph. It reads a support ticket, classifies it,
decides which agent or tool should handle it, answers from the knowledge base or CultPass account data, and escalates
to a human when policy or confidence requires it. Conversation memory is kept per ticket (short-term) and per customer
across tickets (long-term).

This folder is the complete submission. Every artifact needed for review is here: notebooks, source code, tools,
knowledge base, design documents, tests and this README. It does not import or reference anything outside this folder.

## What is in this folder

| Path | Contents |
|---|---|
| `01_external_db_setup.ipynb` | Builds the CultPass account database (`data/external/cultpass.db`): customers, subscriptions, experiences, reservations |
| `02_core_db_setup.ipynb` | Builds the UDA-Hub application database (`data/core/udahub.db`): account, knowledge base, tickets. Defines the 14 knowledge articles added to the 4 provided ones |
| `03_agentic_app.ipynb` | Interactive chat with the agent (`chat_interface` from `utils.py`) |
| `run_demo.py` | Scripted scenarios: resolution, identity, greeting, clarification and escalation |
| `utils.py` | Database helpers and the improved `chat_interface()` loop |
| `agentic/workflow.py` | The LangGraph supervisor graph, built from scratch (no prebuilt workflow). Exports `orchestrator` |
| `agentic/agents/` | One module per agent: triage, supervisor, account, knowledge, resolution, escalation, memory |
| `agentic/tools/` | Database access and tools: CultPass repository, LangChain tools, support-desk store, knowledge-base search |
| `agentic/design/architecture.md` | Architecture design: pattern, diagrams, agent roles, routing rules, information flow, memory design, RAG explanation |
| `agentic/settings.py`, `observability.py`, `state.py` | Configuration, JSON logging and the shared graph state |
| `data/external/` | CultPass seed data (`cultpass_users.jsonl`, `cultpass_experiences.jsonl`), the 4 provided articles (`cultpass_articles.jsonl`) |
| `data/models/` | SQLAlchemy models for the CultPass and UDA-Hub databases |
| `tests/` | 72 tests (unit, routing, tools, memory, end-to-end, error handling) |
| `requirements.txt` | Packages the project needs |
| `requirements-frozen.txt` | Exact versions used to build and test the project |
| `.env.example` | Settings template. Copy to `.env` and add your own key |

The database files (`*.db`) and the `logs/` folder are not included. They are created when you run the notebooks and the
demo (see below).

## Environment

- **Python:** 3.11 (tested with 3.11.9 on Windows 11)
- **Main packages** (exact versions in `requirements-frozen.txt`): langgraph 1.2.25, langchain-core 1.9.0,
  langchain-openai 1.8.6, langgraph-supervisor 0.0.31, sqlalchemy 2.1.9, python-dotenv 1.2.4

## Setup

Run these commands from inside this `solution` folder.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and set `OPENAI_API_KEY`. Leave it empty to run without an LLM: replies are then built directly from the
knowledge-base articles. Use `OPENAI_MODEL` to choose the model (default `gpt-4o-mini`).

## Run order

Run these in order the first time. Use `.\.venv\Scripts\python.exe` for every command, or select `.venv` as the Jupyter
kernel.

| Step | Command or notebook | Result |
|---|---|---|
| 1 | Run `01_external_db_setup.ipynb` from top to bottom | Creates `data/external/cultpass.db` |
| 2 | Run `02_core_db_setup.ipynb` from top to bottom | Creates `data/core/udahub.db` with 18 knowledge articles |
| 3 | `.\.venv\Scripts\python.exe run_demo.py` | Runs the scenarios and prints replies, routes and tool calls |
| 4 | Run `03_agentic_app.ipynb` (chat cell) | Interactive chat. Type `q` to quit |
| 5 | `.\.venv\Scripts\python.exe -m unittest -v` | Runs all tests (no API key or network needed) |

Notebooks 01 and 02 rebuild their databases each time they run, so run them again after changing the seed data or the
article list.

## Running the agent

**From the notebook:** run `03_agentic_app.ipynb`. The chat cell calls `chat_interface(orchestrator, "1")`.

**From Python (a `.py` entry point):**

```python
from utils import chat_interface
from agentic.workflow import orchestrator

chat_interface(orchestrator, "ticket-42")                       # anonymous customer
chat_interface(orchestrator, "ticket-43", customer_id="f556c0") # known customer: Bob Stone
```

Run this from the `solution` folder, for example in a file called `03_agentic_app.py` next to `utils.py`.

**Example conversation:**

```
User: Hi
Assistant: Hi! How can I assist you today? I can help with reservations, your subscription, logging in, billing and more. Just tell me what you need.
User: How do I reserve a spot for an event?
Assistant: You can reserve an experience by opening the CultPass app, selecting your desired event, and tapping 'Reserve'. ...
User: q
Assistant: Goodbye!
```

Seed customers you can use: `f556c0` (Bob Stone, active premium, two reservations), `88382b` (Cathy Bloom, active
premium), `a4ab87` (Alice Kingsley, blocked, so she is always escalated). You can also identify a customer by including
their email address in the message, for example "What reservations do I have? My email is bob.stone@granite.com".

## How the system works

1. **Input:** a ticket is a LangGraph thread. The thread id is the ticket id, which gives short-term memory for the
   session. The message can carry metadata: an optional customer id, the ticket's age and status.
2. **Recall:** the memory agent loads the ticket, the customer's long-term memory and earlier tickets.
3. **Triage:** classifies the message (greeting, login, billing, refund, cancellation, reservation, subscription,
   technical, account, or unknown) and scores urgency and complexity. Policy cases (refunds, deletion, security, a
   request for a person) are flagged for a human.
4. **Supervisor:** routes each step with explicit rules (`agentic/agents/supervisor.py::decide_next`). It sends work to
   the account agent (customer lookup, subscription, reservations), the knowledge agent (retrieval), the resolution agent
   (reply) or the escalation agent (human handoff). A step limit prevents loops.
5. **Resolution:** the reply is grounded in the top knowledge-base article. With an API key, the LLM rephrases that
   article; without one, the article's own wording is used.
6. **Persist:** stores both messages, updates the ticket status (`resolved`, `awaiting_customer`, `escalated`), and
   writes long-term memory for identified customers (resolved issues and preferences).

Outcomes you can expect:

| Message | Route | Status |
|---|---|---|
| "Hi" | greeting → welcome reply | `awaiting_customer` |
| "How do I reserve a spot for an event?" | triage → knowledge → resolution | `resolved` |
| "What reservations do I have?" without identity | triage → account (asks for email) → knowledge | `awaiting_customer` |
| Same message plus an email | account (verified) → knowledge → resolution | `resolved` |
| "I was charged twice, I want a refund" | triage → escalation (refund policy) | `escalated` |
| Blocked customer asks about login | account → escalation (account blocked) | `escalated` |
| "Do you sell gift cards for trips to Mars?" | knowledge → escalation (no relevant article) | `escalated` |

## Design decisions

- **Supervisor pattern:** one node decides the route, and every routing rule is a pure function that is unit-tested.
- **Deterministic triage and retrieval:** classification and knowledge search make no LLM calls. Routing is cheap,
  repeatable and works offline. The LLM is used only to rephrase a grounded reply.
- **Policy before model judgement:** refunds, account deletion, security reports, blocked accounts and requests for a
  person always reach a human.
- **Tools return structured results:** every tool returns `{"ok": ..., "data": ...}` or an error code, so agents never
  handle raw exceptions.
- **RAG (retrieval-augmented generation):** the knowledge agent retrieves articles with a lexical, IDF-weighted search
  (stop words removed, plurals stemmed, synonyms mapped). A confidence score below the threshold escalates the ticket.
  The full method is documented in `agentic/design/architecture.md`, section 9.
- **Long-term memory:** stored in SQLite, one record per customer, kind and key. Semantic search is not used; section 14
  of the design doc lists it as a possible extension.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest -v
```

The suite has 72 tests and runs in about 15 seconds. It uses temporary copies of the databases, so your data is not
changed, and it needs no API key.

| Module | Covers |
|---|---|
| `tests/test_knowledge_base.py` | Retrieval for each topic, escalation for unrelated questions, synonyms, the 14-article requirement, category coverage |
| `tests/test_triage.py` | Classification, greetings versus clarification, urgency, complexity, policy escalation, identity |
| `tests/test_cultpass_tools.py` | Tool results and error codes, validation, quota, missing database |
| `tests/test_supervisor.py` | Every routing rule, the step limit, priority between rules |
| `tests/test_workflow.py` | End-to-end: resolution, escalation, identity, short- and long-term memory, LLM fallback, error recovery, logging |
| `tests/test_llm_setup.py` | Template replies without a key, chat model with a key |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | empty | Enables LLM rephrasing. Empty means template replies |
| `OPENAI_MODEL` | `gpt-4o-mini` | Chat model |
| `KB_CONFIDENCE_THRESHOLD` | `0.5` | Minimum knowledge score to answer |
| `MAX_AGENT_STEPS` | `8` | Routing step limit per message |
| `CULTPASS_DB_PATH`, `UDAHUB_DB_PATH` | `data/external/cultpass.db`, `data/core/udahub.db` | Database locations |
| `UDAHUB_LOG_DIR` | `logs` | Folder for the JSON-lines log |

## Logs

Each decision, tool call and outcome is written to `logs/udahub_agent.jsonl` as one JSON object per line (events such as
`route_decided`, `tool_result`, `reply_composed`, `escalated`, `ticket_persisted`, `node_error`). Search it with any JSON
tool, for example `Get-Content logs\udahub_agent.jsonl | Select-String route_decided`.

## Notes and limitations

- **Sample policy text:** knowledge articles 5 to 18 are written for this project. Check the policy details (the 24-hour
  cancellation window, quota rules) against real CultPass policy before use.
- **Lexical retrieval:** a question is answered only if its wording matches the article terms. Semantic search is
  documented as a next step.
- **In-process chat state:** the conversation state inside the running notebook is lost when the kernel restarts. Ticket
  history and long-term memory are stored in SQLite and persist across restarts.
- **Demo data:** `run_demo.py` adds tickets to `udahub.db` on each run. Run notebook 02 to reset them.
- **Python version:** developed and tested on Python 3.11. Other versions have not been tested.
