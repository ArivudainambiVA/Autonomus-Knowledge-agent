"""Resolution agent: writes the customer-facing reply, grounded in the top knowledge article and the account facts.

The LLM only rephrases content it is given. Without an OPENAI_API_KEY, or if the LLM call fails, a
template reply is built from the article's own suggested phrasing, so the answer always comes from the
knowledge base.
"""
import json
import logging
import os
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from agentic import settings
from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry, latest_user_text

CLARIFY_REPLY = (
    "Could you tell me a bit more about what you need help with? "
    "For example: a login problem, a reservation, or your subscription."
)
GREETING_REPLY = (
    "Hi! How can I assist you today? I can help with reservations, your subscription, "
    "logging in, billing and more. Just tell me what you need."
)
IDENTITY_REPLY = "To check your account details, please share the email address registered with your CultPass account."
NOT_FOUND_REPLY = "I couldn't find a CultPass account with that email address. Please check it and try again."
SUGGESTED_PHRASING = re.compile(r'Suggested phrasing:\*\*\s*"(.+?)"\s*$', re.DOTALL)
SYSTEM_PROMPT = (
    "You are the CultPass customer support assistant. Answer the customer's message using ONLY the "
    "knowledge article and account facts provided. If the article does not cover the question, say so "
    "and offer to connect the customer with a specialist. Never invent prices, dates or policies. "
    "Keep the reply under 120 words, in plain text."
)


def build_llm():
    """Returns the chat model when an API key is configured, otherwise None (template replies only)."""
    if not os.getenv("OPENAI_API_KEY"):
        return None
    return ChatOpenAI(model=settings.OPENAI_MODEL, temperature=0, max_retries=2, timeout=30)


def _suggested_answer(article: dict) -> str:
    match = SUGGESTED_PHRASING.search(article["content"])
    if match:
        return match.group(1).strip()
    return article["content"].split("\n\n")[0].strip()[:400]


def _greeting(state: SupportState) -> str | None:
    customer = state.get("customer")
    memories = state.get("customer_memories") or []
    history = state.get("customer_history") or []
    if not customer or not (memories or history):
        return None

    first_name = customer["full_name"].split()[0]
    parts = [f"Welcome back, {first_name}!"]
    issue = next((m["value"] for m in memories if m["kind"] == "resolved_issue"), None)
    if issue:
        parts.append(f"Last time we helped you with: {issue}.")
    preference = next((m["value"] for m in memories if m["kind"] == "preference"), None)
    if preference:
        parts.append(f"I'll keep your preference for {preference} contact in mind.")
    return " ".join(parts)


def _facts_lines(account_data: dict | None) -> list[str]:
    if not account_data:
        return []
    lines = []
    subscription = account_data.get("subscription")
    if subscription:
        lines.append(
            f"Your {subscription['tier']} plan is {subscription['status']}. "
            f"You have {subscription['quota_remaining']} of {subscription['monthly_quota']} monthly reservations left."
        )
    if "reservations" in account_data:
        active = [r for r in account_data["reservations"] if r["status"] == "reserved"]
        if active:
            upcoming = "; ".join(f"{r['title']} on {r['when'][:16].replace('T', ' ')}" for r in active)
            lines.append(f"Your reservations: {upcoming}.")
        else:
            lines.append("You have no active reservations.")
    return lines


def _template_reply(state: SupportState, article: dict | None, identity_status: str) -> str:
    parts = []
    greeting = _greeting(state)
    if greeting:
        parts.append(greeting)
    if article:
        parts.append(_suggested_answer(article))
    parts.extend(_facts_lines(state.get("account_data")))
    if identity_status == "required":
        parts.append(IDENTITY_REPLY)
    elif identity_status == "not_found":
        parts.append(NOT_FOUND_REPLY)
    return "\n\n".join(parts)


def _llm_reply(llm, state: SupportState, article: dict, identity_status: str) -> str:
    facts = {
        "customer_name": state["customer"]["full_name"] if state.get("customer") else None,
        "account": state.get("account_data"),
        "identity_status": identity_status,
    }
    context = (
        f"Customer message:\n{latest_user_text(state['messages'])}\n\n"
        f"Knowledge article: {article['title']}\n{article['content']}\n\n"
        f"Account facts: {json.dumps(facts, default=str)}\n"
        f"Returning-customer notes: {_greeting(state) or 'none'}\n"
    )
    if identity_status == "required":
        context += "Ask the customer for the email address on their CultPass account so you can check their details.\n"
    response = llm.invoke([SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=context)])
    return str(response.content).strip()


def compose_reply(state: SupportState, llm) -> tuple[str, str, str]:
    """Returns (reply, resolution_status, source) where source is llm, template, greeting or clarification."""
    if state["classification"]["category"] == "greeting":
        return GREETING_REPLY, "awaiting_customer", "greeting"
    if state["classification"]["needs_clarification"]:
        return CLARIFY_REPLY, "awaiting_customer", "clarification"

    identity_status = state.get("identity_status") or "not_needed"
    status = "awaiting_customer" if identity_status in ("required", "not_found") else "resolved"
    article = (state.get("retrieved_articles") or [None])[0]

    if llm is not None and article is not None:
        try:
            return _llm_reply(llm, state, article, identity_status), status, "llm"
        except Exception as exc:  # the template is the safe fallback, so an LLM outage never blocks a reply
            log_event("llm_fallback", level=logging.WARNING, error_type=type(exc).__name__, error=str(exc))
    return _template_reply(state, article, identity_status), status, "template"


def make_resolution_node(services):
    @safe_node("resolution")
    def resolution_node(state: SupportState) -> dict:
        reply, status, source = compose_reply(state, services.llm)
        article = (state.get("retrieved_articles") or [None])[0]
        log_event(
            "reply_composed",
            thread_id=state["thread_id"],
            status=status,
            source=source,
            grounded_in=article["title"] if article else None,
        )
        return {
            "messages": [AIMessage(content=reply, name="resolution")],
            "resolution_status": status,
            "decision_log": [
                *state.get("decision_log", []),
                decision_entry("resolution", "replied", status=status, source=source),
            ],
        }

    return resolution_node
