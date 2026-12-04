"""Memory agent: recalls a customer's history at the start of a turn and persists the outcome at the end.

- Short-term memory: LangGraph's checkpointer keeps the thread's messages between turns (thread_id = ticket id).
- Long-term memory: resolved issues and customer preferences are stored in the support database and
  recalled for returning customers, even when they open a brand new ticket.
"""
import re

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from agentic.observability import GENERIC_ERROR_REPLY, log_event, safe_node
from agentic.state import SupportState, decision_entry, latest_user_text

PREFERENCE_PATTERN = re.compile(
    r"\bprefer(?:s|red)?\s+(?:to\s+be\s+)?(?:contacted\s+)?(?:via|by|through|on)?\s*(email|sms|phone|chat|push)\b",
    re.IGNORECASE,
)
TICKET_STATUS_BY_RESOLUTION = {"resolved": "resolved", "awaiting_customer": "open", "escalated": "escalated"}


def _thread_id(config: RunnableConfig) -> str:
    thread_id = config.get("configurable", {}).get("thread_id")
    if not thread_id:
        raise ValueError("config['configurable']['thread_id'] is required (use the ticket id)")
    return str(thread_id)


def make_recall_node(services):
    @safe_node("recall")
    def recall_node(state: SupportState, config: RunnableConfig) -> dict:
        thread_id = _thread_id(config)
        configurable = config.get("configurable", {})
        ticket = services.store.open_ticket(thread_id, services.account_id)

        memories, history = [], []
        if ticket["customer_ref"]:
            memories = services.store.recall_memories(ticket["udahub_user_id"])
            history = services.store.get_customer_history(ticket["udahub_user_id"], exclude_ticket_id=thread_id)

        log_event(
            "ticket_opened",
            thread_id=thread_id,
            ticket_status=ticket["status"],
            known_customer=bool(ticket["customer_ref"]),
            memories_loaded=len(memories),
            prior_tickets=len(history),
        )
        return {
            "thread_id": thread_id,
            "account_id": services.account_id,
            "ticket": ticket,
            "udahub_user_id": ticket["udahub_user_id"],
            "customer_hint": configurable.get("customer_id"),
            "customer_ref": ticket["customer_ref"],
            "customer": None,
            "identity_status": None,
            "customer_memories": memories,
            "customer_history": history,
            # Per-turn fields are reset here so nothing from the previous turn leaks into this one.
            "classification": {},
            "account_data": None,
            "account_error": None,
            "retrieved_articles": [],
            "confidence": 0.0,
            "tool_usage": [],
            "decision_log": [decision_entry("recall", "ticket_loaded", known_customer=bool(ticket["customer_ref"]))],
            "completed": [],
            "next_agent": None,
            "steps": 0,
            "escalation_reason": None,
            "resolution_status": "in_progress",
        }

    return recall_node


def _final_reply(messages) -> tuple[str, bool]:
    """Returns the reply to store and whether it came from this turn (False means the safety net was used)."""
    if messages and isinstance(messages[-1], AIMessage):
        return str(messages[-1].content), True
    return GENERIC_ERROR_REPLY, False


def make_persist_node(services):
    @safe_node("persist")
    def persist_node(state: SupportState, config: RunnableConfig) -> dict:
        thread_id = _thread_id(config)
        store = services.store
        user_text = latest_user_text(state["messages"])
        reply, from_this_turn = _final_reply(state["messages"])
        classification = state.get("classification") or {}
        status = TICKET_STATUS_BY_RESOLUTION.get(state.get("resolution_status"), "open")

        store.add_message(thread_id, "user", user_text)
        store.add_message(thread_id, "ai", reply)
        store.update_ticket(
            thread_id,
            status=status,
            urgency=classification.get("urgency"),
            complexity=classification.get("complexity"),
            main_issue_type=classification.get("category"),
            escalation_reason=state.get("escalation_reason") if status == "escalated" else None,
            tags=classification.get("category"),
        )

        # Long-term memory is only kept for identified customers (linked ticket), never for anonymous tickets.
        remembered = []
        identified = bool(state.get("customer_ref"))
        udahub_user_id = state.get("udahub_user_id") or state["ticket"]["udahub_user_id"]
        if identified and status == "resolved":
            store.remember(
                state["account_id"], udahub_user_id, thread_id,
                kind="resolved_issue", key=classification.get("category", "general"),
                value=(state.get("retrieved_articles") or [{"title": "account question"}])[0]["title"],
            )
            remembered.append("resolved_issue")
        preference = PREFERENCE_PATTERN.search(user_text)
        if identified and preference:
            store.remember(
                state["account_id"], udahub_user_id, thread_id,
                kind="preference", key="contact_channel", value=preference.group(1).lower(),
            )
            remembered.append("preference")

        log_event(
            "ticket_persisted",
            thread_id=thread_id,
            status=status,
            category=classification.get("category"),
            escalation_reason=state.get("escalation_reason"),
            remembered=remembered,
            fallback_reply_used=not from_this_turn,
        )
        updates = {"next_agent": None}
        if not from_this_turn:
            updates["messages"] = [AIMessage(content=reply, name="safety_net")]
        return updates

    return persist_node
