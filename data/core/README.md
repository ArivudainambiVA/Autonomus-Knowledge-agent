# Core database (`udahub.db`)

`udahub.db` is the support desk database. It stores the account's knowledge base, tickets, the conversation history and
long-term customer memory. The agents read and write it through `agentic/tools/ticket_store.py`.

**Created by:** `02_core_db_setup.ipynb`. The notebook deletes any existing file and rebuilds all tables from scratch,
then loads the knowledge base and one sample ticket. Re-running the notebook resets this database.

**Path:** `data/core/udahub.db` (override with `UDAHUB_DB_PATH`).

## Tables

| Table | Purpose | Key columns |
|---|---|---|
| `accounts` | Tenants of the support desk. CultPass is `cultpass`. | `account_id`, `account_name` |
| `users` | Customers as seen by the support desk. Linked to CultPass by `external_user_id`. Anonymous customers get a placeholder (`anon:<ticket id>`). | `user_id`, `account_id`, `external_user_id`, `user_name` |
| `tickets` | One row per conversation. The ticket id is also the LangGraph thread id. | `ticket_id`, `account_id`, `user_id`, `channel`, `created_at` |
| `ticket_metadata` | Current state of each ticket | `status` (`open`, `resolved`, `escalated`), `main_issue_type`, `urgency`, `complexity`, `escalation_reason`, `tags` |
| `ticket_messages` | Every message in a conversation | `message_id`, `ticket_id`, `role` (`user`, `ai`, `agent`, `system`), `content`, `created_at` |
| `knowledge` | Knowledge-base articles (18 for CultPass) | `article_id`, `account_id`, `title`, `content`, `tags` |
| `customer_memories` | Long-term memory across tickets. One row per customer, kind and key. | `user_id`, `kind` (`resolved_issue` or `preference`), `key`, `value`, `ticket_id` |

`customer_memories` has a unique constraint on (`user_id`, `kind`, `key`), so repeat issues update one record.

## Status values

| Status | Meaning |
|---|---|
| `open` | The customer has been asked for more information, or the conversation is waiting for them |
| `resolved` | The customer was answered from the knowledge base or account data |
| `escalated` | Handed to a human specialist, with `escalation_reason` set |

## Useful queries

Open escalations, with reasons:

```sql
SELECT t.ticket_id, m.escalation_reason, m.urgency, m.created_at
FROM tickets t JOIN ticket_metadata m ON m.ticket_id = t.ticket_id
WHERE m.status = 'escalated';
```

A customer's long-term memory:

```sql
SELECT kind, key, value, updated_at FROM customer_memories WHERE user_id = '<user_id>';
```

## Notes

- If you created this database with an earlier schema, re-run `02_core_db_setup.ipynb`. It rebuilds all tables.
- Timestamps are stored in UTC by SQLite's default function, and in local time for ticket messages.
