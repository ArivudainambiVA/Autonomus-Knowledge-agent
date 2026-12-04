"""Triage agent: classifies a ticket from its content and metadata (age, urgency, complexity) and flags policy escalations.

The classifier is deterministic and makes no LLM call, so routing is cheap, repeatable and testable.
"""
import re
from datetime import datetime, timezone

from agentic import settings
from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry, latest_user_text

# Ordered by priority: the first category with a matching keyword wins.
CATEGORY_KEYWORDS = [
    ("refund_request", ["refund", "money back", "chargeback", "charged twice", "double charged", "double-charged", "duplicate charge"]),
    ("billing_payment", ["billing", "invoice", "receipt", "payment", "charge", "credit card", "debit card"]),
    ("cancellation", ["cancel", "pause", "unsubscribe"]),
    ("login_access", ["log in", "login", "sign in", "password", "locked out", "can't access", "cannot access", "blocked"]),
    ("technical", ["crash", "error", "bug", "not working", "freez", "broken", "loading", "scan"]),
    ("subscription_info", ["subscription", "plan", "quota", "monthly", "remaining", "allowance", "included", "benefit", "tier", "premium"]),
    ("reservation", ["reserv", "booking", "book", "qr", "attend", "event", "experience", "slot"]),
    ("account_profile", ["email", "profile", "my name", "delete my account", "update my"]),
]
CATEGORY_PATTERNS = [
    (category, re.compile(r"\b(?:" + "|".join(re.escape(k) for k in keywords) + ")"))
    for category, keywords in CATEGORY_KEYWORDS
]

URGENT_PATTERN = re.compile(r"\b(?:urgent|asap|immediately|today|tonight|right now|emergency|tomorrow)\b")
HIGH_COMPLEXITY_PATTERN = re.compile(
    r"\b(?:refund|chargeback|legal|lawyer|lawsuit|gdpr|delete my account|data deletion|fraud|stolen|hacked|unauthori[sz]ed)\b"
)
HUMAN_REQUEST_PATTERN = re.compile(
    r"\b(?:human|real person|supervisor|manager|(?:speak|talk) (?:to|with) (?:an? )?(?:agent|person|someone))\b"
)
PERSONAL_PATTERN = re.compile(r"\b(?:my|mine|status|remaining|left|do i have|i have)\b")
GREETING_PATTERN = re.compile(r"^\s*(?:hi|hello|hey|hiya|howdy|greetings|good\s+(?:morning|afternoon|evening))\b")

# Categories whose answer depends on one customer's own account data.
ACCOUNT_CATEGORIES = {"login_access", "billing_payment", "cancellation", "reservation", "account_profile", "subscription_info"}
# Personal questions in these categories cannot be answered without knowing who the customer is.
IDENTITY_CATEGORIES = {"billing_payment", "cancellation", "reservation", "account_profile", "subscription_info"}

ESCALATION_REASON_BY_CATEGORY = {"refund_request": "refund_policy"}


def _matching_categories(lowered: str) -> list[str]:
    return [category for category, pattern in CATEGORY_PATTERNS if pattern.search(lowered)]


def classify_ticket(text: str, *, ticket_age_hours: float = 0.0, previous_status: str | None = None) -> dict:
    """Pure function: returns the routing decision for one customer message."""
    lowered = text.lower()
    matches = _matching_categories(lowered)
    if matches:
        category = matches[0]
    elif GREETING_PATTERN.match(lowered):
        category = "greeting"  # a greeting with no topic gets a welcome, not a clarification request
    else:
        category = "unknown"
    words = lowered.split()

    urgency = "normal"
    reasons = []
    if URGENT_PATTERN.search(lowered):
        urgency = "high"
        reasons.append("time-sensitive wording")
    if previous_status == "open" and ticket_age_hours > settings.STALE_TICKET_HOURS:
        urgency = "high"
        reasons.append("open ticket older than 24 hours")

    complexity = "low"
    if len(matches) >= 3:
        complexity = "medium"
        reasons.append("several topics in one message")
    if HIGH_COMPLEXITY_PATTERN.search(lowered):
        complexity = "high"
        reasons.append("policy or security sensitive")

    requires_human = category == "refund_request" or complexity == "high" or bool(HUMAN_REQUEST_PATTERN.search(lowered))
    escalation_reason = None
    if requires_human:
        if HUMAN_REQUEST_PATTERN.search(lowered):
            escalation_reason = "customer_requested_human"
        else:
            escalation_reason = ESCALATION_REASON_BY_CATEGORY.get(category, "high_complexity")

    return {
        "category": category,
        "urgency": urgency,
        "complexity": complexity,
        "needs_account": category in ACCOUNT_CATEGORIES,
        "identity_required": category in IDENTITY_CATEGORIES and bool(PERSONAL_PATTERN.search(lowered)),
        "requires_human": requires_human,
        "needs_clarification": category == "unknown" and len(words) < 3,
        "escalation_reason": escalation_reason,
        "reasons": reasons,
    }


def _hours_since(created_at: datetime | None) -> float:
    if created_at is None:
        return 0.0
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # database timestamps are stored as naive UTC
    return max((now - created_at).total_seconds() / 3600, 0.0)


@safe_node("triage")
def triage_node(state: SupportState) -> dict:
    ticket = state["ticket"]
    text = latest_user_text(state["messages"])
    classification = classify_ticket(
        text,
        ticket_age_hours=_hours_since(ticket.get("created_at")),
        previous_status=ticket.get("status"),
    )
    log_event("ticket_classified", thread_id=state["thread_id"], **classification)
    return {
        "classification": classification,
        "decision_log": [
            *state.get("decision_log", []),
            decision_entry(
                "triage",
                "classified",
                category=classification["category"],
                urgency=classification["urgency"],
                complexity=classification["complexity"],
                requires_human=classification["requires_human"],
            ),
        ],
    }
