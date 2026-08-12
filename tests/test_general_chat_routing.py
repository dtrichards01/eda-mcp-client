"""Tests for general-chat vs EDA routing."""

import unittest

from eda_mcp_client.web.query_resolver import (
    is_affirmative_web_search_followup,
    is_eda_query,
    is_intentional_workflow_query,
    plan_immediate_web_search,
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

    def test_immediate_web_search_heuristic(self) -> None:
        q = "which teams are in the worldcup quarter finals"
        self.assertEqual(plan_immediate_web_search(q), q)
        self.assertIsNone(plan_immediate_web_search("what is 2+2"))
        self.assertIsNone(plan_immediate_web_search("hi"))


if __name__ == "__main__":
    unittest.main()


def test_web_search_instruction_mentions_no_cutoff():
    from eda_mcp_client.web.chat import GENERAL_SYSTEM_PROMPT, WEB_SEARCH_ANSWER_INSTRUCTION

    assert "cutoff" in GENERAL_SYSTEM_PROMPT.lower() or "training" in GENERAL_SYSTEM_PROMPT.lower()
    assert "cutoff" in WEB_SEARCH_ANSWER_INSTRUCTION.lower()
    assert "web search" in WEB_SEARCH_ANSWER_INSTRUCTION.lower()


def test_strip_knowledge_cutoff_boilerplate():
    from eda_mcp_client.web.formatters import strip_knowledge_cutoff_boilerplate

    raw = (
        "Argentina and France are in the quarter-finals. "
        "My knowledge cutoff is October 2023, so I cannot provide current information."
    )
    out = strip_knowledge_cutoff_boilerplate(raw)
    assert "October 2023" not in out
    assert "Argentina" in out
