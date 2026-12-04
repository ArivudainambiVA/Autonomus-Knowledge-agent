"""Structured JSON-lines logging for routing decisions, tool calls, node errors and outcomes.

Each line is one JSON object with `ts`, `level`, `event` and the event's fields, so the
log can be searched with `grep`, `jq` or any log tool, e.g.
    jq 'select(.event == "tool_result" and .ok == false)' logs/udahub_agent.jsonl
"""
import json
import logging
from datetime import datetime, timezone
from functools import wraps

from langchain_core.messages import AIMessage

from agentic import settings

LOG_FILE = settings.LOG_DIR / "udahub_agent.jsonl"
GENERIC_ERROR_REPLY = (
    "Sorry, something went wrong while handling your request. "
    "I've passed it to our support team, and they will follow up with you."
)
_logger = logging.getLogger("udahub.agent")


class _JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        return json.dumps(payload, default=str, ensure_ascii=False)


def _configure():
    if _logger.handlers:
        return
    settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(_JsonFormatter())
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


def log_event(event, level=logging.INFO, **fields):
    _configure()
    _logger.log(level, event, extra={"fields": fields})


def safe_node(node_name):
    """Turns an unexpected exception inside a graph node into a logged escalation instead of a crashed chat turn."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(state, *args, **kwargs):
            try:
                return fn(state, *args, **kwargs)
            except Exception as exc:
                log_event(
                    "node_error",
                    level=logging.ERROR,
                    node=node_name,
                    thread_id=state.get("thread_id"),
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
                return {
                    "messages": [AIMessage(content=GENERIC_ERROR_REPLY, name="error")],
                    "escalation_reason": "internal_error",
                    "next_agent": "escalation",
                    "resolution_status": "escalated",
                }

        return wrapper

    return decorator
