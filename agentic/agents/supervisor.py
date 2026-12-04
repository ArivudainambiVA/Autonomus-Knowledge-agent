"""Supervisor agent: the only node that decides which specialist runs next (supervisor pattern).

Specialists never call each other. They write their results to state and return here, and the
supervisor reads the state and routes. This keeps every routing rule in one readable function.
"""
from agentic import settings
from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry


def decide_next(state: SupportState) -> tuple[str, str]:
    """Pure routing function: returns (next_agent, reason)."""
    if state.get("steps", 0) >= settings.MAX_AGENT_STEPS:
        return "escalation", "max_steps_exceeded"
    if state.get("escalation_reason") == "internal_error":
        return "escalation", "internal_error"

    classification = state["classification"]
    completed = set(state.get("completed", []))

    if classification["needs_clarification"]:
        return "resolution", "needs_clarification"
    if classification["requires_human"]:
        return "escalation", classification["escalation_reason"]
    if classification["category"] == "greeting":
        return "resolution", "greeting"
    if classification["needs_account"] and "account" not in completed:
        return "account", "needs_account_data"
    if state.get("account_error"):
        return "escalation", "account_system_unavailable"

    customer = state.get("customer")
    if customer and customer["is_blocked"]:
        return "escalation", "account_blocked"

    if "knowledge" not in completed:
        return "knowledge", "needs_knowledge"
    if state.get("confidence", 0.0) < settings.KB_CONFIDENCE_THRESHOLD:
        return "escalation", "no_relevant_article"
    return "resolution", "answer_from_knowledge"


@safe_node("supervisor")
def supervisor_node(state: SupportState) -> dict:
    next_agent, reason = decide_next(state)
    steps = state.get("steps", 0) + 1
    log_event(
        "route_decided",
        thread_id=state["thread_id"],
        next_agent=next_agent,
        reason=reason,
        step=steps,
        category=state["classification"].get("category"),
    )
    updates = {
        "next_agent": next_agent,
        "steps": steps,
        "decision_log": [*state.get("decision_log", []), decision_entry("supervisor", f"route:{next_agent}", reason=reason)],
    }
    if next_agent == "escalation":
        updates["escalation_reason"] = reason
    return updates


def route_from_supervisor(state: SupportState) -> str:
    return state["next_agent"]
