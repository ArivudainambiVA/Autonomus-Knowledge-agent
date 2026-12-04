# Agents

Each module in this folder is one agent. An agent is either a LangGraph node (it reads and writes the shared
`SupportState`) or a pure function used by the supervisor. Agents never call each other directly: the supervisor
(`supervisor.py`) decides the route, and each specialist returns its result to state.

## Agent list

| Agent | Module | Graph node | Role |
|---|---|---|---|
| Memory: recall | `memory_agent.py` | `recall` | Starts each turn. Opens or loads the ticket for this thread, loads the customer's long-term memory and earlier tickets, and resets per-turn state. |
| Triage | `triage.py` | `triage` | Classifies the message into a category (greeting, login, billing, refund, cancellation, reservation, subscription, technical, account, or unknown). Scores urgency and complexity, and flags policy cases for a human. |
| Supervisor | `supervisor.py` | `supervisor` | Chooses the next agent using the routing rules in `decide_next()`. Enforces the step limit. |
| Account | `account_agent.py` | `account` | Identifies the customer (linked ticket, customer id from the client, or email in the message). Fetches subscription status and reservations. Raises urgency for reservations starting within 48 hours. |
| Knowledge | `knowledge_agent.py` | `knowledge` | Searches the knowledge base for the message and records the confidence score of the best article. |
| Resolution | `resolution_agent.py` | `resolution` | Writes the customer-facing reply. Greetings get a welcome, unclear requests get a clarifying question, and answers are grounded in the top article. Uses the LLM when configured. |
| Escalation | `escalation_agent.py` | `escalation` | Hands the ticket to a human with a customer-friendly explanation and a reference number. |
| Memory: persist | `memory_agent.py` | `persist` | Ends each turn. Stores both messages, updates ticket status and metadata, and writes long-term memory (resolved issues and preferences). Guarantees every turn ends with a reply. |

## Routing (supervisor)

`decide_next()` applies these rules in order; the first match wins:

1. Step limit reached → escalate (`max_steps_exceeded`)
2. Internal error in an earlier node → escalate (`internal_error`)
3. Message unclear (under three words, no topic) → resolution (clarifying question, `needs_clarification`)
4. Human requested, or refund / high-complexity case → escalate (`customer_requested_human`, `refund_policy`, `high_complexity`)
5. Greeting with no topic → resolution (welcome reply, `greeting`)
6. Personal question needing account data → account agent (`needs_account_data`)
7. Account system unavailable → escalate (`account_system_unavailable`)
8. Customer blocked → escalate (`account_blocked`)
9. Knowledge not yet searched → knowledge agent (`needs_knowledge`)
10. Confidence below `KB_CONFIDENCE_THRESHOLD` → escalate (`no_relevant_article`)
11. Otherwise → resolution (answer from the article, `answer_from_knowledge`)

## Shared conventions

- **State:** every agent reads from and writes to `agentic/state.py::SupportState`. Each agent appends an entry to
  `decision_log` and, for tool calls, to `tool_usage`, so the full trail is visible with
  `orchestrator.get_state_history(config)`.
- **Errors:** agents are wrapped with `safe_node` (`agentic/observability.py`). An unexpected exception is logged as
  `node_error`, and the turn continues to escalation with a generic apology. The chat never crashes.
- **Logging:** each decision is logged as a JSON line (`route_decided`, `ticket_classified`, `account_checked`,
  `knowledge_searched`, `reply_composed`, `escalated`, `ticket_persisted`, `node_error`).
- **Pure functions:** `classify_ticket()` and `decide_next()` make no database or network calls, so they are tested
  directly in `tests/test_triage.py` and `tests/test_supervisor.py`.

## Adding a new agent

1. Create a module here with a node function (`def my_node(state) -> dict`) that returns only the state keys it changes.
2. Wrap it with `@safe_node("my_node")` and log decisions with `log_event`.
3. Add a routing rule to `decide_next()` in `supervisor.py`, and add a test in `tests/test_supervisor.py`.
4. Register the node and its edges in `agentic/workflow.py::build_workflow`.
5. Document the agent in `agentic/design/architecture.md`.
