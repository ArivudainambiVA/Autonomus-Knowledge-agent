"""Supervisor routing: every branch of the routing rules, tested as a pure function."""
import unittest

from agentic.agents.supervisor import decide_next

BASE_CLASSIFICATION = {
    "category": "subscription_info",
    "urgency": "normal",
    "complexity": "low",
    "needs_account": False,
    "identity_required": False,
    "requires_human": False,
    "needs_clarification": False,
    "escalation_reason": None,
    "reasons": [],
}


def state(**overrides):
    base = {"classification": dict(BASE_CLASSIFICATION), "completed": [], "steps": 1, "confidence": 0.0}
    base.update(overrides)
    return base


class SupervisorRoutingTests(unittest.TestCase):
    def test_clarification_goes_straight_to_resolution(self):
        s = state(classification={**BASE_CLASSIFICATION, "needs_clarification": True})
        self.assertEqual(decide_next(s), ("resolution", "needs_clarification"))

    def test_greeting_goes_straight_to_resolution(self):
        s = state(classification={**BASE_CLASSIFICATION, "category": "greeting"})
        self.assertEqual(decide_next(s), ("resolution", "greeting"))

    def test_human_request_beats_greeting(self):
        s = state(classification={**BASE_CLASSIFICATION, "category": "greeting", "requires_human": True, "escalation_reason": "customer_requested_human"})
        self.assertEqual(decide_next(s), ("escalation", "customer_requested_human"))

    def test_policy_escalation_skips_all_specialists(self):
        s = state(classification={**BASE_CLASSIFICATION, "requires_human": True, "escalation_reason": "refund_policy"})
        self.assertEqual(decide_next(s), ("escalation", "refund_policy"))

    def test_account_data_is_fetched_before_knowledge(self):
        s = state(classification={**BASE_CLASSIFICATION, "needs_account": True})
        self.assertEqual(decide_next(s), ("account", "needs_account_data"))

    def test_account_failure_escalates(self):
        s = state(
            classification={**BASE_CLASSIFICATION, "needs_account": True},
            completed=["account"],
            account_error="database offline",
        )
        self.assertEqual(decide_next(s), ("escalation", "account_system_unavailable"))

    def test_blocked_customer_escalates(self):
        s = state(
            classification={**BASE_CLASSIFICATION, "needs_account": True},
            completed=["account"],
            customer={"user_id": "a4ab87", "is_blocked": True},
        )
        self.assertEqual(decide_next(s), ("escalation", "account_blocked"))

    def test_knowledge_runs_once_before_resolution(self):
        self.assertEqual(decide_next(state()), ("knowledge", "needs_knowledge"))

    def test_low_confidence_escalates(self):
        s = state(completed=["knowledge"], confidence=0.1)
        self.assertEqual(decide_next(s), ("escalation", "no_relevant_article"))

    def test_confident_answer_goes_to_resolution(self):
        s = state(completed=["knowledge"], confidence=0.8)
        self.assertEqual(decide_next(s), ("resolution", "answer_from_knowledge"))

    def test_step_limit_prevents_routing_loops(self):
        s = state(steps=8, completed=["knowledge"], confidence=0.9)
        self.assertEqual(decide_next(s), ("escalation", "max_steps_exceeded"))

    def test_internal_error_escalates(self):
        s = state(escalation_reason="internal_error")
        self.assertEqual(decide_next(s), ("escalation", "internal_error"))
