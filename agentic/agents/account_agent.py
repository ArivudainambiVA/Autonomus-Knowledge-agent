"""Account agent: identifies the customer and fetches their CultPass data through the tools.

Identity comes from (in order): the ticket's linked customer, the customer id the client passed in,
or an email address written in the message. Personal questions that cannot be answered without an
identity are flagged as `identity_required`, so the resolution agent asks for the email address.
"""
import re
from datetime import datetime, timedelta

from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry, latest_user_text, tool_entry

EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SUBSCRIPTION_CATEGORIES = {"subscription_info", "cancellation", "billing_payment"}
RESERVATION_CATEGORIES = {"reservation"}
UPCOMING_WINDOW = timedelta(hours=48)


def _identify(state: SupportState, call, identity_required: bool):
    """Returns (customer, identity_status, error_message)."""
    reference = state.get("customer_ref") or state.get("customer_hint")
    if reference:
        result = call("lookup_customer", {"user_id": reference})
        if result["ok"]:
            return result["data"], "verified", None
        if result["error"]["code"] != "customer_not_found":
            return None, None, result["error"]["message"]

    email = EMAIL_IN_TEXT.search(latest_user_text(state["messages"]))
    if email:
        result = call("find_customer_by_email", {"email": email.group(0)})
        if result["ok"]:
            return result["data"], "verified", None
        if result["error"]["code"] != "customer_not_found":
            return None, None, result["error"]["message"]
        return None, "not_found", None

    return None, ("required" if identity_required else "not_needed"), None


def _upcoming_reservation(reservations: list[dict]) -> bool:
    now = datetime.now()
    for reservation in reservations:
        starts_at = datetime.fromisoformat(reservation["when"])
        if reservation["status"] == "reserved" and now <= starts_at <= now + UPCOMING_WINDOW:
            return True
    return False


def make_account_node(services):
    tools = {tool.name: tool for tool in services.cultpass_tools}

    @safe_node("account")
    def account_node(state: SupportState) -> dict:
        usage = []

        def call(tool_name: str, args: dict) -> dict:
            result = tools[tool_name].invoke(args)
            usage.append(tool_entry(tool_name, args, result))
            return result

        classification = dict(state["classification"])
        category = classification["category"]
        customer, identity_status, error = _identify(state, call, classification["identity_required"])

        updates = {
            "customer": customer,
            "customer_ref": customer["user_id"] if customer else state.get("customer_ref"),
            "identity_status": identity_status,
            "account_data": None,
            "account_error": error,
        }

        if customer and error is None:
            udahub_user_id = services.store.link_customer(state["thread_id"], customer["user_id"], customer["full_name"])
            updates["udahub_user_id"] = udahub_user_id
            updates["customer_memories"] = services.store.recall_memories(udahub_user_id)
            updates["customer_history"] = services.store.get_customer_history(udahub_user_id, exclude_ticket_id=state["thread_id"])

            account_data = {}
            if category in SUBSCRIPTION_CATEGORIES:
                result = call("get_subscription_status", {"user_id": customer["user_id"]})
                if result["ok"]:
                    account_data["subscription"] = result["data"]
                elif result["error"]["code"] == "subscription_not_found":
                    account_data["subscription"] = None
                else:
                    updates["account_error"] = result["error"]["message"]

            if category in RESERVATION_CATEGORIES and updates["account_error"] is None:
                result = call("list_reservations", {"user_id": customer["user_id"]})
                if result["ok"]:
                    account_data["reservations"] = result["data"]
                    if _upcoming_reservation(result["data"]) and classification["urgency"] != "high":
                        classification["urgency"] = "high"
                        classification["reasons"] = [*classification["reasons"], "reservation starts within 48 hours"]
                else:
                    updates["account_error"] = result["error"]["message"]

            updates["account_data"] = account_data or None

        log_event(
            "account_checked",
            thread_id=state["thread_id"],
            identity_status=identity_status,
            tools=[entry["tool"] for entry in usage],
            account_error=updates["account_error"],
        )
        updates.update({
            "classification": classification,
            "tool_usage": [*state.get("tool_usage", []), *usage],
            "completed": [*state.get("completed", []), "account"],
            "decision_log": [
                *state.get("decision_log", []),
                decision_entry("account", "checked", identity_status=identity_status, tools=[e["tool"] for e in usage]),
            ],
        })
        return updates

    return account_node
