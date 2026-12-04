"""Triage: classification, urgency, complexity and policy escalation decisions."""
import unittest

from agentic.agents.triage import classify_ticket


class TriageTests(unittest.TestCase):
    def test_login_problem_is_classified_as_login_access(self):
        result = classify_ticket("I can't log in to my Cultpass account.")
        self.assertEqual(result["category"], "login_access")
        self.assertFalse(result["requires_human"])

    def test_refund_request_is_routed_to_a_human_for_policy_reasons(self):
        result = classify_ticket("I was charged twice and want a refund")
        self.assertEqual(result["category"], "refund_request")
        self.assertTrue(result["requires_human"])
        self.assertEqual(result["escalation_reason"], "refund_policy")

    def test_security_or_deletion_request_has_high_complexity(self):
        result = classify_ticket("Someone hacked my account, please delete my account")
        self.assertEqual(result["complexity"], "high")
        self.assertEqual(result["escalation_reason"], "high_complexity")

    def test_explicit_request_for_a_person_is_escalated(self):
        result = classify_ticket("Can I talk to a real person about my plan?")
        self.assertEqual(result["escalation_reason"], "customer_requested_human")

    def test_time_sensitive_wording_raises_urgency(self):
        result = classify_ticket("My experience is tomorrow and I can't get my QR code")
        self.assertEqual(result["urgency"], "high")
        self.assertIn("time-sensitive wording", result["reasons"])

    def test_stale_open_ticket_raises_urgency_from_ticket_age(self):
        result = classify_ticket("Still waiting for an answer about my plan", ticket_age_hours=30, previous_status="open")
        self.assertEqual(result["urgency"], "high")
        self.assertIn("open ticket older than 24 hours", result["reasons"])

    def test_fresh_ticket_keeps_normal_urgency(self):
        result = classify_ticket("What is included in my plan?", ticket_age_hours=0.2, previous_status="open")
        self.assertEqual(result["urgency"], "normal")

    def test_personal_question_requires_customer_identity(self):
        result = classify_ticket("What is included in my subscription?")
        self.assertEqual(result["category"], "subscription_info")
        self.assertTrue(result["identity_required"])

    def test_general_question_does_not_require_identity(self):
        result = classify_ticket("How do I reserve a spot for an event?")
        self.assertEqual(result["category"], "reservation")
        self.assertFalse(result["identity_required"])

    def test_greeting_is_a_greeting_not_a_clarification_request(self):
        result = classify_ticket("Hi")
        self.assertEqual(result["category"], "greeting")
        self.assertFalse(result["needs_clarification"])

    def test_greeting_with_no_topic_is_welcomed(self):
        result = classify_ticket("Hello, I need help")
        self.assertEqual(result["category"], "greeting")

    def test_greeting_with_a_topic_is_routed_by_the_topic(self):
        result = classify_ticket("Hi, I can't log in")
        self.assertEqual(result["category"], "login_access")

    def test_vague_request_without_greeting_needs_clarification(self):
        result = classify_ticket("help")
        self.assertTrue(result["needs_clarification"])

    def test_several_topics_in_one_message_raise_complexity(self):
        result = classify_ticket("I was charged, my app crashes and my reservation is wrong")
        self.assertEqual(result["complexity"], "medium")

    def test_one_topic_with_related_keywords_stays_low_complexity(self):
        result = classify_ticket("How do I cancel my subscription?")
        self.assertEqual(result["complexity"], "low")

    def test_empty_message_needs_clarification(self):
        result = classify_ticket("   ")
        self.assertTrue(result["needs_clarification"])

    def test_long_unknown_question_is_not_asked_for_clarification(self):
        result = classify_ticket("Do you sell gift cards for trips to Mars?")
        self.assertFalse(result["needs_clarification"])
        self.assertEqual(result["category"], "unknown")
