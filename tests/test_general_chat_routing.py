"""Tests for general-chat vs EDA routing."""

import unittest

from eda_mcp_client.web.query_resolver import (
    is_affirmative_web_search_followup,
    is_eda_query,
    is_intentional_workflow_query,
    plan_web_search_followup,
    should_route_general_chat,
)
from eda_mcp_client.web.tool_router import auto_tool_calls_for_query


class TestGeneralChatRouting(unittest.TestCase):
    def test_worldcup_not_eda(self) -> None:
        q = "which teams are in the worldcup quarter finals"
        self.assertFalse(is_eda_query(q, None))
        self.assertTrue(should_route_general_chat(q, [], []))

    def test_worldcup_not_transaction_prefetch(self) -> None:
        q = "which teams are in the worldcup quarter finals"
        self.assertEqual(auto_tool_calls_for_query(q), [])

    def test_yes_after_web_search_offer(self) -> None:
        prior = [
            {"role": "user", "content": "which teams are in the worldcup quarter finals"},
            {
                "role": "assistant",
                "content": "Would you like me to perform a web search for the latest updates?",
            },
        ]
        self.assertTrue(is_affirmative_web_search_followup("yes", prior))
        self.assertFalse(is_intentional_workflow_query("yes", prior))
        self.assertFalse(is_eda_query("yes", prior))
        self.assertTrue(should_route_general_chat("yes", prior, []))
        plan = plan_web_search_followup("yes", prior)
        self.assertIsNotNone(plan)
        self.assertIn("worldcup", plan["query"].lower())

    def test_yes_without_pending_not_workflow(self) -> None:
        self.assertFalse(is_intentional_workflow_query("yes", []))
        self.assertFalse(is_eda_query("yes", None))

    def test_confirm_with_pending_is_workflow(self) -> None:
        prior = [
            {"role": "user", "content": "run create-fabric fabric_name=test fabric_namespace=eda"},
            {
                "role": "assistant",
                "content": "Dry-run submitted for fabric **test** in namespace **eda**. Reply **confirm** to apply.",
            },
        ]
        self.assertTrue(is_intentional_workflow_query("yes", prior))


if __name__ == "__main__":
    unittest.main()
