# CultPass Support Agents: Architecture Design

## 1. Overview

The system answers CultPass customer support tickets. Each ticket is a LangGraph thread (`thread_id` = ticket id).
Every customer message is processed through the same graph, which classifies the ticket, fetches account data when
needed, retrieves knowledge-base articles, and either replies or hands the ticket to a human.

**Pattern: Supervisor.** One supervisor node is the only place that decides which specialist runs next. Specialists
never call each other. They write their result to shared state and return control to the supervisor. This keeps every
routing rule in one function (`agentic/agents/supervisor.py::decide_next`), which is pure and unit-tested.

## 2. Architecture diagram

```mermaid
flowchart TD
    START([Customer message]) --> recall
    recall["recall<br/>Memory agent (read)"] --> triage
    triage["triage<br/>Triage agent"] --> supervisor
    supervisor{{"supervisor<br/>Supervisor"}}
    supervisor -- "needs account data" --> account["account<br/>Account agent"]
    account --> supervisor
    supervisor -- "needs knowledge" --> knowledge["knowledge<br/>Knowledge agent"]
    knowledge --> supervisor
    supervisor -- "confident answer" --> resolution["resolution<br/>Resolution agent"]
    supervisor -- "policy, blocked, low confidence, error" --> escalation["escalation<br/>Escalation agent"]
    resolution --> persist["persist<br/>Memory agent (write)"]
    escalation --> persist
    persist --> END([Reply + ticket state])
```

ASCII version:

```
 customer message
        |
        v
   [recall]  --->  [triage]  --->  [supervisor] <------------+
                                     |   |   |   |            |
                 needs account data -+   |   |   +- needs    |
                                         |   |      knowledge |
                    +--------------------+   |                |
                    v                        |                |
               [account] -------------------+----------------+
                                             |
                       confident answer      |  policy / blocked / low confidence / error
                           v                 v
                    [resolution]        [escalation]
                           \                 /
                            v               v
                              [persist]
                                  |
                                  v
                           reply to customer
```

## 3. Agents and responsibilities

| Agent (graph node) | Module | Responsibility | Reads from state | Writes to state | Tools / stores |
|---|---|---|---|---|---|
| Memory: recall | `agents/memory_agent.py` | Opens or loads the ticket for this thread. Loads the customer's long-term memory and earlier tickets. Resets per-turn fields. | `configurable.thread_id`, `configurable.customer_id` | `ticket`, `customer_ref`, `customer_memories`, `customer_history`, per-turn resets | Ticket store (udahub DB) |
| Triage | `agents/triage.py` | Classifies the message into a category. Scores urgency and complexity. Flags policy escalations and clarification needs. | `messages`, `ticket` (age, status) | `classification`, `decision_log` | None (deterministic rules) |
| Supervisor | `agents/supervisor.py` | Routes to the next specialist, or to escalation, using `decide_next()`. Enforces a step limit. | `classification`, `completed`, `customer`, `account_error`, `confidence` | `next_agent`, `steps`, `escalation_reason` | None |
| Account | `agents/account_agent.py` | Identifies the customer (ticket link, client customer id, or email in the message). Fetches subscription and reservations. Raises urgency for reservations starting within 48 hours. | `customer_ref`, `customer_hint`, `messages`, `classification` | `customer`, `identity_status`, `account_data`, `account_error`, `tool_usage`, `customer_memories`, `customer_history` | CultPass tools |
| Knowledge | `agents/knowledge_agent.py` | Retrieves the top knowledge-base articles for the message and computes a confidence score. | `messages` | `retrieved_articles`, `confidence` | `KnowledgeBase` (udahub `knowledge` table) |
| Resolution | `agents/resolution_agent.py` | Writes the customer-facing reply, grounded in the top article and account facts. Uses the LLM if configured, otherwise a template from the article. | `retrieved_articles`, `account_data`, `identity_status`, `customer_memories` | `messages` (AI reply), `resolution_status` | Optional `ChatOpenAI` |
| Escalation | `agents/escalation_agent.py` | Hands the ticket to a human with a customer-facing explanation and an internal reason. | `escalation_reason`, `thread_id` | `messages` (handoff), `resolution_status = escalated` | None |
| Memory: persist | `agents/memory_agent.py` | Stores both turn messages, updates ticket metadata, links the customer, writes long-term memories (resolved issues, preferences). Guarantees the turn ends with an AI reply. | Full state | Ticket store writes | udahub DB |

## 4. Routing decisions

`decide_next()` evaluates these rules in order. The first match wins.

| # | Condition | Route | Reason logged |
|---|---|---|---|
| 1 | `steps >= MAX_AGENT_STEPS` (default 8) | escalation | `max_steps_exceeded` |
| 2 | Internal error in a previous node | escalation | `internal_error` |
| 3 | Message needs clarification (under 3 words, no topic, e.g. "help") | resolution (asks for details) | `needs_clarification` |
| 4 | Policy escalation: refund request, high complexity, or the customer asked for a person | escalation | `refund_policy`, `high_complexity`, `customer_requested_human` |
| 5 | Greeting with no topic (e.g. "Hi", "Hello, I need help") | resolution (welcome reply) | `greeting` |
| 6 | Category needs account data and the account agent has not run | account | `needs_account_data` |
| 7 | Account lookup failed (CultPass database unavailable) | escalation | `account_system_unavailable` |
| 8 | Customer is blocked | escalation | `account_blocked` |
| 9 | Knowledge agent has not run | knowledge | `needs_knowledge` |
| 10 | Top article confidence below `KB_CONFIDENCE_THRESHOLD` (default 0.5) | escalation | `no_relevant_article` |
| 11 | Otherwise | resolution | `answer_from_knowledge` |

Classification uses content plus metadata:

- **Content:** keyword categories with fixed priority (refund, billing, cancellation, login, technical, subscription, reservation, account profile). Unknown topics are routed to the knowledge agent, which escalates if nothing matches.
- **Date:** a ticket open for more than 24 hours raises urgency. A reservation starting within 48 hours raises urgency (set by the account agent, using the experience date).
- **Urgency words:** "today", "tomorrow", "urgent", and similar raise urgency.
- **Complexity:** refunds, deletion, security and legal wording give high complexity. Three or more distinct topics give medium.

## 5. Information flow (example)

Customer asks: *"What reservations do I have? My email is bob.stone@granite.com"*

1. **recall** opens thread `t-123`, finds no linked customer, and resets per-turn state.
2. **triage** returns `category=reservation`, `identity_required=true`, `urgency=normal`, `complexity=low`.
3. **supervisor** → `account` (needs account data).
4. **account** finds the email with `find_customer_by_email`, links the ticket to Bob, loads his memories and earlier tickets, then calls `list_reservations`. It raises urgency to high if a reservation starts within 48 hours.
5. **supervisor** → `knowledge` (the email is removed from the search query first).
6. **knowledge** returns "How to Reserve a Spot for an Event" with confidence 0.8.
7. **supervisor** → `resolution`.
8. **resolution** writes the reply: his reservations, plus the article guidance. A "Welcome back" greeting appears only when he has earlier tickets or saved memories.
9. **persist** stores both messages, sets the ticket to `resolved`, and writes the long-term memory `resolved_issue`.

## 6. Inputs and outputs

**Input (per turn):**

- `messages`: one `HumanMessage` with the customer's text.
- `config.configurable.thread_id`: the ticket id. Required.
- `config.configurable.customer_id` (optional): CultPass user id, if the client already knows the customer.

**Output (per turn):**

- `messages[-1]`: the `AIMessage` reply shown to the customer. It is always an AI message, even when a node fails.
- `resolution_status`: `resolved`, `awaiting_customer` (needs clarification or the customer's email), or `escalated`.
- `classification`, `retrieved_articles`, `confidence`, `account_data`, `tool_usage`, `decision_log`, `escalation_reason`: the audit trail. Read it with `orchestrator.get_state_history(config)`.
- Database writes: ticket, messages, ticket metadata, customer link, long-term memories.
- JSON-lines log in `logs/udahub_agent.jsonl`.

**Input types the system handles:**

| Input | Handled by | Typical outcome |
|---|---|---|
| How-to question, anonymous | triage → knowledge → resolution | `resolved` |
| Personal question, no identity | account (asks for identity) → knowledge → resolution | `awaiting_customer` |
| Personal question with an email | account (verified) → knowledge → resolution | `resolved` with account facts |
| Refund, deletion or security report | triage → escalation | `escalated` (policy) |
| Blocked customer | account → escalation | `escalated` |
| Off-topic or unknown question | knowledge → escalation | `escalated` (no article) |
| Greeting, e.g. "Hi" | triage → resolution (welcome reply: "Hi! How can I assist you today?") | `awaiting_customer` |
| Vague request, e.g. "help" | triage → resolution (clarifying question) | `awaiting_customer` |
| Unexpected failure (for example a database error) | safety nets → escalation | `escalated` with a generic apology |

## 7. Tools (support operations)

All tools return `{"ok": true, "data": ...}` or `{"ok": false, "error": {"code", "message"}}`. Agents never see exceptions.

| Tool | Purpose | Error codes |
|---|---|---|
| `lookup_customer(user_id)` | Name, email, blocked status | `invalid_input`, `customer_not_found`, `data_unavailable` |
| `find_customer_by_email(email)` | Identify the customer from the message | `invalid_input`, `customer_not_found`, `data_unavailable` |
| `get_subscription_status(user_id)` | Tier, status, monthly quota, quota remaining | `subscription_not_found`, `invalid_input`, `data_unavailable` |
| `list_reservations(user_id)` | Reservations with experience title, date and status | `invalid_input`, `data_unavailable` |

Tools go through `CultPassRepository` (`agentic/tools/cultpass_db.py`), which is the data-access layer for the external CultPass database. The support database (tickets, messages, memories, knowledge) goes through `TicketStore` (`agentic/tools/ticket_store.py`).

## 8. Memory design

| Type | Scope | Implementation | What it holds |
|---|---|---|---|
| Short-term (state) | One thread (one ticket) | LangGraph `MemorySaver` checkpointer keyed by `thread_id`, plus `messages` with `add_messages` | Messages in this conversation, and per-turn state |
| Session | Same as short-term | Thread id = ticket id. `get_state_history(config)` exposes messages and `tool_usage` | Audit of the session |
| Long-term | Across tickets, per customer | `customer_memories` table: `resolved_issue` (per category) and `preference` (for example, contact channel) | Used for "Welcome back" greetings and preferences |
| Ticket history | Across tickets, per customer | `tickets` and `ticket_messages` tables | Earlier tickets shown in `customer_history` |

Long-term memory is upserted per (customer, kind, key), so repeat issues update one record rather than piling up.

**Limitation:** `MemorySaver` is in-process. Conversation state in LangGraph is lost on restart, but the ticket history and long-term memory are in SQLite and survive. For durable graph state, swap in `SqliteSaver` from `langgraph-checkpoint-sqlite`. The graph code does not change.

## 9. Knowledge retrieval and confidence

- Articles are indexed once per process. Each article has terms from its title, tags and body.
- A query's terms are normalised (stop words removed, plurals stemmed, synonyms mapped, for example "cancelled" → "cancellation").
- **Confidence** = share of the query's IDF weight covered by the best article. Terms no article contains get a neutral weight.
- **Ranking** favours articles whose title or tags match. Confidence is then reported for that article.
- Off-topic questions score 0 and escalate. The threshold is `KB_CONFIDENCE_THRESHOLD`.
- Every reply is grounded in one article: either its "Suggested phrasing" (template) or the LLM rephrasing that article (when an API key is configured).

## 10. Error handling and edge cases

- **Missing data:** if `cultpass.db` is missing, tools return `data_unavailable`. The supervisor escalates with `account_system_unavailable`.
- **Node failures:** `safe_node` turns exceptions into a logged `node_error`, a generic apology, and an escalation. The graph never crashes a chat turn.
- **Persistence failures:** if persistence fails, the customer still gets a reply. `persist` adds a generic reply when the turn has none.
- **LLM failures:** if the LLM call fails, the resolution agent falls back to the article template.
- **Routing loops:** the step limit (`MAX_AGENT_STEPS`) forces escalation.
- **Unknown identity:** personal questions ask for the account email. A wrong email gets a "not found" reply.
- **Blocked accounts:** the customer gets a neutral "under review" message. The reason is not disclosed.
- **Stale tickets:** an open ticket older than 24 hours is marked high urgency.

## 11. Observability

Every decision is one JSON line in `logs/udahub_agent.jsonl`, with `ts`, `level`, `event` and fields. Events:

| Event | When | Key fields |
|---|---|---|
| `ticket_opened` | Recall | `thread_id`, `known_customer`, `prior_tickets` |
| `ticket_classified` | Triage | `category`, `urgency`, `complexity`, `reasons` |
| `route_decided` | Supervisor | `next_agent`, `reason`, `step` |
| `account_checked` | Account | `identity_status`, `tools`, `account_error` |
| `tool_result` | Each tool call | `tool`, `ok`, `error_code` |
| `knowledge_searched` | Knowledge | `matches`, `confidence`, `top_article` |
| `reply_composed` | Resolution | `status`, `source` (llm / template / clarification), `grounded_in` |
| `escalated` | Escalation | `reason`, `category` |
| `ticket_persisted` | Persist | `status`, `remembered`, `fallback_reply_used` |
| `node_error` | Any node failure | `node`, `error_type`, `error` |

Example query: `jq 'select(.event == "route_decided")' logs/udahub_agent.jsonl`

## 12. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | (unset) | Enables LLM rephrasing in the resolution agent. Without it, template replies are used |
| `OPENAI_MODEL` | `gpt-4o-mini` | Chat model |
| `KB_CONFIDENCE_THRESHOLD` | `0.5` | Below this, the ticket escalates |
| `MAX_AGENT_STEPS` | `8` | Routing step limit |
| `CULTPASS_DB_PATH` | `data/external/cultpass.db` | External CultPass database |
| `UDAHUB_DB_PATH` | `data/core/udahub.db` | Support database |
| `UDAHUB_ACCOUNT_ID` | `cultpass` | Account whose knowledge base is used |
| `UDAHUB_LOG_DIR` | `logs/` | Log folder |

## 13. Design choices

- **Deterministic triage and retrieval.** Classification and knowledge search make no LLM calls. Routing is cheap, repeatable and testable offline. The LLM is used only to rephrase grounded content, so its cost and latency are limited to one call per reply.
- **Rules over model judgement for policy.** Refunds, deletion, security and blocked accounts always reach a human, whatever the model would say.
- **Tools return envelopes, not exceptions.** Agents branch on `ok`, so error handling is uniform.
- **Pure routing function.** `decide_next` has no I/O, so every route is unit-tested.
- **Notebook compatibility.** `from agentic.workflow import orchestrator` and `chat_interface(orchestrator, ticket_id)` work as before.

## 14. Possible extensions

- Semantic retrieval with embeddings, replacing the lexical score (behind the same `KnowledgeBase.search` interface).
- Sentiment scoring to raise urgency for frustrated customers.
- Multi-channel intake (email, chat, social) feeding the same graph.
- A/B testing of routing thresholds, using the `route_decided` events.
- MCP servers for refunds and account changes, using FastMCP.
