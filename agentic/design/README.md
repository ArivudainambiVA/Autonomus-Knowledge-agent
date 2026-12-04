# Design

This folder holds the architecture design for the CultPass support agents.

## Documents

| File | Contents |
|---|---|
| [`architecture.md`](architecture.md) | The full design: pattern (supervisor), architecture diagram (Mermaid and ASCII), agent roles and responsibilities, routing rules, information flow, inputs and outputs, tools, memory model, knowledge retrieval and confidence scoring, error handling, observability, configuration and design choices |

## Summary

- **Pattern:** Supervisor. One node decides which specialist runs next. Specialists write results to shared state and
  return control to the supervisor.
- **Specialists:** triage, account, knowledge, resolution, escalation, and memory (recall at the start of a turn,
  persist at the end).
- **Memory:** short-term state per thread (ticket), ticket history per customer, and long-term memory of resolved issues
  and preferences.
- **Inputs:** a customer message, a thread id (the ticket id), and an optional customer id.
- **Outputs:** an AI reply, a resolution status (`resolved`, `awaiting_customer`, or `escalated`), an audit trail in state,
  and structured logs.

## Keeping the design current

Update `architecture.md` whenever you change:

- an agent's responsibilities or the state it reads and writes
- a routing rule in `agentic/agents/supervisor.py`
- a tool's input, output or error codes
- a configuration setting
