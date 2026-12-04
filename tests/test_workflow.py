"""End-to-end workflow: resolution, escalation, identity, memory and error-handling scenarios (offline, no LLM)."""
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from tests.support import ALICE, BOB, SupportTestCase

from agentic.agents.resolution_agent import CLARIFY_REPLY, GREETING_REPLY, IDENTITY_REPLY
from agentic.observability import GENERIC_ERROR_REPLY, LOG_FILE


class EndToEndTests(SupportTestCase):
    def test_general_question_is_answered_from_the_knowledge_base(self):
        result = self.ask("t-howto", "How do I reserve a spot for an event?")
        reply = self.last_reply(result)
        self.assertIn("CultPass app", reply)
        self.assertEqual(result["resolution_status"], "resolved")
        self.assertEqual(self.store.get_ticket_metadata("t-howto")["status"], "resolved")
        self.assertEqual(result["tool_usage"], [])

    def test_refund_request_is_escalated_with_reference(self):
        result = self.ask("t-refund", "I was charged twice for my subscription, I want a refund")
        self.assertEqual(result["resolution_status"], "escalated")
        self.assertIn("support lead", self.last_reply(result))
        self.assertIn("t-refund", self.last_reply(result))
        metadata = self.store.get_ticket_metadata("t-refund")
        self.assertEqual(metadata["status"], "escalated")
        self.assertEqual(metadata["escalation_reason"], "refund_policy")

    def test_unknown_topic_escalates_because_no_article_matches(self):
        result = self.ask("t-unknown", "Do you sell gift cards for trips to Mars?")
        self.assertEqual(result["escalation_reason"], "no_relevant_article")
        self.assertEqual(result["resolution_status"], "escalated")

    def test_greeting_gets_a_welcome_reply(self):
        result = self.ask("t-hi", "Hi")
        self.assertEqual(self.last_reply(result), GREETING_REPLY)
        self.assertIn("How can I assist you today?", self.last_reply(result))
        self.assertEqual(result["resolution_status"], "awaiting_customer")
        self.assertEqual(result["tool_usage"], [])

    def test_vague_request_asks_for_clarification(self):
        result = self.ask("t-help", "help")
        self.assertEqual(self.last_reply(result), CLARIFY_REPLY)
        self.assertEqual(result["resolution_status"], "awaiting_customer")

    def test_personal_question_without_identity_asks_for_email(self):
        result = self.ask("t-anon", "What reservations do I have?")
        self.assertIn(IDENTITY_REPLY, self.last_reply(result))
        self.assertEqual(result["identity_status"], "required")
        self.assertEqual(result["resolution_status"], "awaiting_customer")

    def test_email_in_message_identifies_customer_and_fetches_account_data(self):
        result = self.ask("t-email", "What reservations do I have? My email is bob.stone@granite.com")
        self.assertEqual(result["customer"]["user_id"], BOB)
        self.assertEqual(result["identity_status"], "verified")
        self.assertIn("find_customer_by_email", [u["tool"] for u in result["tool_usage"]])
        self.assertIn("Your reservations", self.last_reply(result))
        self.assertEqual(result["resolution_status"], "resolved")

    def test_unknown_email_reports_not_found(self):
        result = self.ask("t-noemail", "What reservations do I have? nobody@example.com")
        self.assertEqual(result["identity_status"], "not_found")
        self.assertIn("couldn't find a CultPass account", self.last_reply(result))

    def test_email_address_is_not_used_as_topic_words(self):
        result = self.ask("t-topic", "What reservations do I have? My email is bob.stone@granite.com")
        self.assertNotEqual(result["retrieved_articles"][0]["title"], "Notification and Contact Preferences")

    def test_subscription_status_uses_the_subscription_tool(self):
        result = self.ask("t-sub", "How many monthly reservations do I have left?", customer_id=BOB)
        self.assertIn("get_subscription_status", [u["tool"] for u in result["tool_usage"]])
        self.assertIn("2 of 4 monthly reservations left", self.last_reply(result))

    def test_blocked_customer_is_escalated_after_account_check(self):
        result = self.ask("t-blocked", "I can't log in to my account", customer_id=ALICE)
        self.assertEqual(result["escalation_reason"], "account_blocked")
        self.assertEqual(result["resolution_status"], "escalated")

    def test_customer_can_ask_for_a_human(self):
        result = self.ask("t-human", "Please let me talk to a real person about my plan")
        self.assertEqual(result["escalation_reason"], "customer_requested_human")

    def test_short_term_memory_keeps_the_conversation_in_one_thread(self):
        self.ask("t-thread", "How do I reserve a spot for an event?")
        result = self.ask("t-thread", "And how do I cancel a reservation?")
        human_turns = [m.content for m in result["messages"] if m.type == "human"]
        self.assertEqual(len(human_turns), 2)
        history = self.store.get_messages("t-thread")
        self.assertEqual([m["role"] for m in history], ["user", "ai", "user", "ai"])

    def test_turns_are_persisted_with_outcome_metadata(self):
        self.ask("t-persist", "I can't log in to my account")
        history = self.store.get_messages("t-persist")
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(history[-1]["role"], "ai")
        self.assertEqual(self.store.get_ticket_metadata("t-persist")["main_issue_type"], "login_access")

    def test_returning_customer_gets_personalised_greeting_from_long_term_memory(self):
        self.ask("t-old", "How do I cancel my subscription?", customer_id=BOB)
        result = self.ask("t-new", "How do I reserve a spot for an event?", customer_id=BOB)
        reply = self.last_reply(result)
        self.assertTrue(reply.startswith("Welcome back, Bob!"))
        self.assertIn("Last time we helped you with", reply)
        self.assertEqual(len(result["customer_history"]), 1)
        self.assertEqual(result["customer_history"][0]["ticket_id"], "t-old")

    def test_preference_is_remembered_across_tickets(self):
        self.ask("t-pref", "I prefer SMS for updates. How do I reserve a spot?", customer_id=BOB)
        result = self.ask("t-pref2", "How do I cancel my subscription?", customer_id=BOB)
        self.assertIn("preference for sms contact", self.last_reply(result))

    def test_llm_rephrases_grounded_in_article_when_available(self):
        self.services.llm = FakeListChatModel(responses=["LLM grounded answer"])
        result = self.ask("t-llm", "How do I reserve a spot for an event?")
        self.assertEqual(self.last_reply(result), "LLM grounded answer")
        self.assertEqual(result["decision_log"][-1]["details"]["source"], "llm")

    def test_llm_failure_falls_back_to_the_article_template(self):
        class BrokenLLM(FakeListChatModel):
            def invoke(self, *args, **kwargs):
                raise RuntimeError("rate limited")

        self.services.llm = BrokenLLM(responses=[])
        result = self.ask("t-llm-fail", "How do I reserve a spot for an event?")
        self.assertIn("CultPass app", self.last_reply(result))
        self.assertEqual(result["decision_log"][-1]["details"]["source"], "template")

    def test_unexpected_error_is_escalated_not_raised(self):
        def broken_search(query, top_k=3):
            raise RuntimeError("index corrupted")

        self.services.kb.search = broken_search
        result = self.ask("t-error", "How do I reserve a spot for an event?")
        self.assertEqual(result["escalation_reason"], "internal_error")
        self.assertIn("Something went wrong", self.last_reply(result))

    def test_missing_cultpass_database_escalates_gracefully(self):
        self.cultpass_path.unlink()
        result = self.ask("t-nodb", "What reservations do I have? bob.stone@granite.com")
        self.assertEqual(result["escalation_reason"], "account_system_unavailable")
        self.assertEqual(result["resolution_status"], "escalated")

    def test_every_turn_ends_with_a_customer_reply(self):
        result = self.ask("t-safety", "How do I reserve a spot for an event?")
        self.assertNotEqual(self.last_reply(result), GENERIC_ERROR_REPLY)
        self.assertEqual(result["messages"][-1].type, "ai")

    def test_failed_persistence_still_gives_the_customer_a_reply(self):
        def broken_add_message(ticket_id, role, content):
            raise RuntimeError("disk full")

        self.services.store.add_message = broken_add_message
        result = self.ask("t-persist-fail", "How do I reserve a spot for an event?")
        self.assertEqual(self.last_reply(result), GENERIC_ERROR_REPLY)

    def test_decisions_and_tool_calls_are_logged_as_json(self):
        self.ask("t-log", "What reservations do I have? bob.stone@granite.com")
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
        events = [line for line in lines if '"thread_id": "t-log"' in line]
        self.assertTrue(any('"event": "route_decided"' in line for line in events))
        self.assertTrue(any('"event": "tool_result"' in line for line in lines))
