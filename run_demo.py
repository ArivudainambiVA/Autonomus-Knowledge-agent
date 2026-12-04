"""Scripted support scenarios for the CultPass support agents: successful resolution, escalation and identity handling.

Run from this folder (after notebooks 01 and 02):
    python run_demo.py

Each run opens new tickets, so udahub.db keeps a record of every scenario. Every decision, tool call
and outcome is written as JSON lines to logs/udahub_agent.jsonl.
"""
import uuid
from collections import Counter

from agentic.observability import LOG_FILE
from agentic.workflow import orchestrator

BOB = "f556c0"    # active premium customer, two reservations
ALICE = "a4ab87"  # blocked customer

SCENARIOS = [
    ("SUCCESS - general question, anonymous customer",
     None, "How do I reserve a spot for an event?"),
    ("SUCCESS - personal question, customer identified by email",
     None, "What reservations do I have? My email is bob.stone@granite.com"),
    ("SUCCESS - returning customer, new ticket (long-term memory)",
     BOB, "How do I cancel my subscription?"),
    ("IDENTITY - personal question without knowing the customer",
     None, "How many monthly reservations do I have left?"),
    ("GREETING - customer says hello",
     None, "Hi"),
    ("CLARIFICATION - request too vague to route",
     None, "help"),
    ("ESCALATION - refund request (policy requires a human)",
     BOB, "I was charged twice for my subscription, I want a refund"),
    ("ESCALATION - blocked customer account",
     ALICE, "I can't log in to my account"),
    ("ESCALATION - no relevant knowledge article",
     None, "Do you sell gift cards for trips to Mars?"),
]


def run_scenario(title: str, customer_id: str | None, question: str) -> dict:
    thread_id = f"demo-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": thread_id, "customer_id": customer_id}}
    result = orchestrator.invoke({"messages": [{"role": "user", "content": question}]}, config=config)

    print("=" * 78)
    print(title)
    print(f"ticket:   {thread_id}")
    print(f"customer: {question}")
    print(f"agent:    {result['messages'][-1].content}")
    print(f"status:   {result['resolution_status']}")
    print(f"category: {result['classification']['category']} | urgency: {result['classification']['urgency']} | "
          f"complexity: {result['classification']['complexity']}")
    routes = [e["details"]["reason"] for e in result["decision_log"] if e["node"] == "supervisor"]
    print(f"route:    {' -> '.join(routes)}")
    if result["tool_usage"]:
        tools = ", ".join(f"{t['tool']}({'ok' if t['ok'] else t['error_code']})" for t in result["tool_usage"])
        print(f"tools:    {tools}")
    return result


def main():
    outcomes = Counter()
    for title, customer_id, question in SCENARIOS:
        result = run_scenario(title, customer_id, question)
        outcomes[result["resolution_status"]] += 1
    print("=" * 78)
    print("Outcomes:", dict(outcomes))
    print(f"Structured log: {LOG_FILE}")


if __name__ == "__main__":
    main()
