"""Mock MCP prompt catalog tests."""
import unittest
from unittest.mock import MagicMock

from eda_mcp_client.web.workflow_wizard import (
    build_prompt_catalog,
    format_prompt_catalog_display,
)


def _mock_prompt(name, title="T", description="d"):
    m = MagicMock()
    m.name = name
    m.title = title
    m.description = description
    m.arguments = []
    return m


class WorkflowPromptCatalogTests(unittest.TestCase):
    def test_build_prompt_catalog_enriches_diagnostic(self):
        payload = build_prompt_catalog(
            [_mock_prompt("islping", "ISL Ping")],
            [{
                "metadata": {"name": "fabrics-islping"},
                "spec": {"flowDefinitionResource": {"kind": "IslPing"}},
            }],
        )
        self.assertEqual(len(payload["prompts"]), 1)
        p = payload["prompts"][0]
        self.assertEqual(p["run_mode"], "start_workflow")
        self.assertIn("addressFamily", [f["name"] for f in p["form_schema"]])

    def test_format_display_lists_prompts(self):
        payload = build_prompt_catalog([_mock_prompt("deploy-fabric", "Deploy")], [])
        display = format_prompt_catalog_display(payload)
        self.assertIn("deploy-fabric", display["markdown"])


if __name__ == "__main__":
    unittest.main()

