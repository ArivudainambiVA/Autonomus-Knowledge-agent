"""Escalation agent: hands the ticket to a human specialist with a customer-friendly explanation and an internal reason."""
from langchain_core.messages import AIMessage

from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry

REASON_TEXT = {
    "customer_requested_human": "You asked to speak with a person.",
    "refund_policy": "Refund requests are reviewed by our support lead.",
    "high_complexity": "This request needs a specialist's review.",
    "account_blocked": "Your account is currently under review.",
    "no_relevant_article": "I couldn't find a reliable answer in our knowledge base.",
    "account_system_unavailable": "I can't reach our account system right now.",
    "max_steps_exceeded": "This request needs more help than I can give on my own.",
    "internal_error": "Something went wrong while I was handling your request.",
}


@safe_node("escalation")
def escalation_node(state: SupportState) -> dict:
    reason = state.get("escalation_reason") or "unspecified"
    category = state.get("classification", {}).get("category")
    text = (
        f"{REASON_TEXT.get(reason, 'This request needs a human specialist.')} "
        "I've passed your case to a CultPass support specialist, who will follow up with you. "
        f"Your reference is {state['thread_id']}."
    )
    log_event("escalated", thread_id=state["thread_id"], reason=reason, category=category)
    return {
        "messages": [AIMessage(content=text, name="escalation")],
        "resolution_status": "escalated",
        "decision_log": [
            *state.get("decision_log", []),
            decision_entry("escalation", "handed_off", reason=reason),
        ],
    }
