"""Shared state passed between LangGraph nodes for one support conversation (one thread = one ticket)."""
from datetime import datetime, timezone
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.graph.message import add_messages


class SupportState(TypedDict, total=False):
    # Short-term memory: the thread's messages. `add_messages` appends each turn to the history.
    messages: Annotated[list[AnyMessage], add_messages]

    thread_id: str
    account_id: str
    ticket: dict
    udahub_user_id: str  # support-profile id of the linked customer (or the anonymous placeholder)
    customer_hint: str | None   # CultPass user id passed in by the client, if known
    customer_ref: str | None    # CultPass user id already linked to this ticket
    customer: dict | None       # CultPass customer details, loaded this turn
    identity_status: str | None  # verified | required | not_found | not_needed

    # Long-term memory: loaded for returning customers, written back on resolution.
    customer_memories: list[dict]
    customer_history: list[dict]

    classification: dict
    account_data: dict | None
    account_error: str | None
    retrieved_articles: list[dict]
    confidence: float

    # Per-turn audit trail, readable with get_state_history(thread_id).
    tool_usage: list[dict]
    decision_log: list[dict]
    completed: list[str]

    next_agent: str | None
    steps: int
    escalation_reason: str | None
    resolution_status: str


def latest_user_text(messages: list[AnyMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return str(message.content).strip()
    return ""


def decision_entry(node: str, decision: str, **details) -> dict:
    return {
        "node": node,
        "decision": decision,
        "details": details,
        "at": datetime.now(timezone.utc).isoformat(),
    }


def tool_entry(tool: str, args: dict, result: dict) -> dict:
    return {
        "tool": tool,
        "args": args,
        "ok": result["ok"],
        "error_code": None if result["ok"] else result["error"]["code"],
        "at": datetime.now(timezone.utc).isoformat(),
    }
