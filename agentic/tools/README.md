# Tools

This folder holds everything the agents use to reach data: the CultPass customer data (read-only), the support
database (tickets, messages and memory), the knowledge base, and the LangChain tools that wrap them. Agents never write
SQL or open database connections directly.

## Modules

| Module | What it provides |
|---|---|
| `cultpass_db.py` | `CultPassRepository`: read access to `data/external/cultpass.db` (users, subscriptions, reservations, experiences). Raises `DataUnavailable` if the database is missing. |
| `cultpass_tools.py` | `build_cultpass_tools(repo)`: the LangChain tools used by the account agent. |
| `ticket_store.py` | `TicketStore`: the support database (`data/core/udahub.db`). Tickets, messages, customer links, ticket metadata, customer history, long-term memory and knowledge articles. |
| `knowledge_base.py` | `KnowledgeBase`: lexical search over the knowledge articles, with a confidence score. |

## Tools for agents

Each tool returns a structured envelope, so agents branch on `ok` instead of catching exceptions:

```python
{"ok": True,  "data": {...}}                                 # success
{"ok": False, "error": {"code": "...", "message": "..."}}    # failure
```

| Tool | Input | Returns | Error codes |
|---|---|---|---|
| `lookup_customer` | `user_id` (CultPass id, 1–64 characters) | Name, email, blocked status | `invalid_input`, `customer_not_found`, `data_unavailable` |
| `find_customer_by_email` | `email` (valid format, case-insensitive match) | Same as `lookup_customer` | `invalid_input`, `customer_not_found`, `data_unavailable` |
| `get_subscription_status` | `user_id` | Tier, status, monthly quota, `quota_remaining` (quota minus active reservations) | `invalid_input`, `subscription_not_found`, `data_unavailable` |
| `list_reservations` | `user_id` | Reservations with experience title, location, date, status, premium flag (earliest first) | `invalid_input`, `data_unavailable` |

Unexpected exceptions are converted to `unexpected_error`, so a tool never crashes the graph. Every call is logged as a
`tool_result` event.

## Support database (`TicketStore`)

| Method | Purpose |
|---|---|
| `open_ticket(ticket_id, account_id)` | Returns the ticket for a thread, creating it on first contact with an anonymous customer placeholder |
| `link_customer(ticket_id, cultpass_id, name)` | Links the ticket to a customer's support profile (created on first use) |
| `add_message(ticket_id, role, content)` | Stores a message (`user` or `ai`), timestamped |
| `get_messages(ticket_id)` / `get_ticket_metadata(ticket_id)` | Reads history and ticket status |
| `update_ticket(ticket_id, ...)` | Updates status, urgency, complexity, issue type, escalation reason and tags |
| `get_customer_history(user_id, exclude_ticket_id)` | Earlier tickets for a returning customer, with the opening question |
| `remember(...)` / `recall_memories(user_id)` | Long-term memory (upserted per customer, kind and key) |
| `list_articles(account_id)` | Knowledge-base articles for the account |

## Knowledge base search

`KnowledgeBase.search(query, top_k=3)` returns the best-matching articles with a `score` between 0 and 1.

- **Normalisation:** stop words are removed, plurals are stemmed, and synonyms are mapped to one term (for example
  "cancelled", "cancelation" and "cancel" all become "cancellation", and "reserve" matches "reservation").
- **Confidence (`score`):** the share of the query's weight covered by the article. Terms that no article contains
  count with a neutral weight, so they lower confidence without drowning out known terms.
- **Ranking:** articles whose title or tags match the query rank above articles that only mention it.
- **Threshold:** the supervisor escalates when the best score is below `KB_CONFIDENCE_THRESHOLD` (default 0.5).
- **Index:** built once per process from the articles table. Call `refresh()` after changing articles.

## Adding a tool

1. Add a method to `CultPassRepository` (or `TicketStore`) that returns plain dictionaries, not ORM objects.
2. Add a `@tool` function inside `build_cultpass_tools()` that validates input and returns `ok(...)` or `fail(...)`.
3. Return the new tool from `build_cultpass_tools()`. The account agent looks tools up by name.
4. Add tests in `tests/test_cultpass_tools.py` for success, validation and the missing-data case.
