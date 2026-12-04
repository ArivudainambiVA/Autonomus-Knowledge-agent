"""CultPass tools: structured envelopes, input validation, error handling and DB abstraction."""
from pathlib import Path

from tests.support import ALICE, BOB, SupportTestCase

from agentic.tools.cultpass_db import CultPassRepository


class CultPassToolTests(SupportTestCase):
    def tool(self, name):
        return next(t for t in self.services.cultpass_tools if t.name == name)

    def test_lookup_customer_returns_profile(self):
        result = self.tool("lookup_customer").invoke({"user_id": BOB})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["full_name"], "Bob Stone")
        self.assertFalse(result["data"]["is_blocked"])

    def test_lookup_customer_reports_blocked_status(self):
        result = self.tool("lookup_customer").invoke({"user_id": ALICE})
        self.assertTrue(result["data"]["is_blocked"])

    def test_lookup_customer_rejects_invalid_input(self):
        result = self.tool("lookup_customer").invoke({"user_id": "   "})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "invalid_input")

    def test_lookup_unknown_customer_returns_not_found(self):
        result = self.tool("lookup_customer").invoke({"user_id": "nobody"})
        self.assertEqual(result["error"]["code"], "customer_not_found")

    def test_find_customer_by_email_ignores_case(self):
        result = self.tool("find_customer_by_email").invoke({"email": "BOB.STONE@granite.com"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["user_id"], BOB)

    def test_find_customer_by_email_rejects_malformed_email(self):
        result = self.tool("find_customer_by_email").invoke({"email": "not-an-email"})
        self.assertEqual(result["error"]["code"], "invalid_input")

    def test_subscription_status_reports_remaining_quota(self):
        result = self.tool("get_subscription_status").invoke({"user_id": BOB})
        self.assertEqual(result["data"]["tier"], "premium")
        self.assertEqual(result["data"]["monthly_quota"], 4)
        self.assertEqual(result["data"]["quota_remaining"], 2)  # two active reservations

    def test_subscription_status_for_customer_without_subscription(self):
        result = self.tool("get_subscription_status").invoke({"user_id": "unknown"})
        self.assertEqual(result["error"]["code"], "subscription_not_found")

    def test_list_reservations_returns_titles_in_date_order(self):
        result = self.tool("list_reservations").invoke({"user_id": BOB})
        self.assertTrue(result["ok"])
        whens = [r["when"] for r in result["data"]]
        self.assertEqual(whens, sorted(whens))
        self.assertEqual(len(result["data"]), 2)

    def test_missing_database_is_reported_not_raised(self):
        repo = CultPassRepository(Path(self.tmp_dir) / "does-not-exist.db")
        from agentic.tools.cultpass_tools import build_cultpass_tools

        lookup = build_cultpass_tools(repo)[0]
        result = lookup.invoke({"user_id": BOB})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "data_unavailable")
