"""LangChain tools that give agents structured access to CultPass customer data.

Every tool returns an envelope so agents never parse exceptions:
    success -> {"ok": True,  "data": ...}
    failure -> {"ok": False, "error": {"code": ..., "message": ...}}
"""
import re

from langchain_core.tools import tool

from agentic.observability import log_event
from agentic.tools.cultpass_db import CultPassRepository, DataUnavailable

MAX_ID_LENGTH = 64
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ok(data) -> dict:
    return {"ok": True, "data": data}


def fail(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _clean_id(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if 0 < len(cleaned) <= MAX_ID_LENGTH else None


def _run(tool_name: str, action) -> dict:
    """Shared error handling, so every tool reports failures in the same envelope."""
    try:
        result = action()
    except DataUnavailable as exc:
        result = fail("data_unavailable", str(exc))
    except Exception as exc:  # a tool must never crash the graph
        result = fail("unexpected_error", f"{exc.__class__.__name__}: {exc}")
    log_event(
        "tool_result",
        tool=tool_name,
        ok=result["ok"],
        error_code=None if result["ok"] else result["error"]["code"],
    )
    return result


def build_cultpass_tools(repo: CultPassRepository) -> list:
    """Builds the tools bound to one repository, so tests can point them at a temporary database."""

    @tool
    def lookup_customer(user_id: str) -> dict:
        """Get a CultPass customer's name, email and blocked status by their CultPass user id."""

        def action():
            clean_id = _clean_id(user_id)
            if clean_id is None:
                return fail("invalid_input", f"user_id must be 1-{MAX_ID_LENGTH} characters")
            customer = repo.get_user(clean_id)
            if customer is None:
                return fail("customer_not_found", f"No CultPass customer with id {clean_id}")
            return ok(customer)

        return _run("lookup_customer", action)

    @tool
    def find_customer_by_email(email: str) -> dict:
        """Find a CultPass customer by the email address on their account."""

        def action():
            clean_email = email.strip() if isinstance(email, str) else ""
            if not EMAIL_PATTERN.match(clean_email):
                return fail("invalid_input", "email must be a valid email address")
            customer = repo.find_user_by_email(clean_email)
            if customer is None:
                return fail("customer_not_found", "No CultPass customer with that email")
            return ok(customer)

        return _run("find_customer_by_email", action)

    @tool
    def get_subscription_status(user_id: str) -> dict:
        """Get a CultPass customer's subscription status, tier and remaining monthly quota."""

        def action():
            clean_id = _clean_id(user_id)
            if clean_id is None:
                return fail("invalid_input", f"user_id must be 1-{MAX_ID_LENGTH} characters")
            subscription = repo.get_subscription(clean_id)
            if subscription is None:
                return fail("subscription_not_found", f"No subscription for customer {clean_id}")
            used = repo.count_active_reservations(clean_id)
            subscription["quota_remaining"] = max(subscription["monthly_quota"] - used, 0)
            return ok(subscription)

        return _run("get_subscription_status", action)

    @tool
    def list_reservations(user_id: str) -> dict:
        """List a CultPass customer's reservations with experience title, date and status."""

        def action():
            clean_id = _clean_id(user_id)
            if clean_id is None:
                return fail("invalid_input", f"user_id must be 1-{MAX_ID_LENGTH} characters")
            return ok(repo.list_reservations(clean_id))

        return _run("list_reservations", action)

    return [lookup_customer, find_customer_by_email, get_subscription_status, list_reservations]
