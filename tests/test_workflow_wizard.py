"""Mock MCP prompt catalog tests."""
import unittest
from unittest.mock import MagicMock

from eda_mcp_client.web.workflow_wizard import (
    build_prompt_catalog,
    build_workflows_catalog,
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
    def test_build_workflows_catalog_enriches_diagnostic(self):
        defs = [{
            "metadata": {"name": "fabrics-islping"},
            "spec": {"flowDefinitionResource": {"kind": "IslPing"}},
        }]
        payload = build_workflows_catalog([_mock_prompt("islping", "ISL Ping")], defs)
        self.assertEqual(len(payload["workflows"]), 1)
        p = payload["workflows"][0]
        self.assertEqual(p["run_mode"], "start_workflow")
        self.assertIn("addressFamily", [f["name"] for f in p["form_schema"]])
        prompts = build_prompt_catalog([_mock_prompt("islping", "ISL Ping")], defs)
        self.assertEqual(len(prompts["prompts"]), 0)

    def test_format_display_lists_prompts(self):
        payload = build_prompt_catalog([_mock_prompt("deploy-fabric", "Deploy")], [])
        display = format_prompt_catalog_display(payload)
        self.assertIn("deploy-fabric", display["markdown"])


if __name__ == "__main__":
    unittest.main()

def test_build_prompt_catalog_excludes_diagnostics():
    from eda_mcp_client.web.workflow_wizard import build_prompt_catalog, build_workflows_catalog

    mcp = [
        {"name": "deploy-fabric", "title": "Deploy", "arguments": []},
        {"name": "islping", "title": "ISL Ping", "arguments": []},
    ]
    prompts = build_prompt_catalog(mcp, [])
    workflows = build_workflows_catalog(mcp, [])
    assert len(prompts["prompts"]) == 1
    assert prompts["prompts"][0]["name"] == "deploy-fabric"
    assert len(workflows["workflows"]) == 1
    assert workflows["workflows"][0]["name"] == "islping"
    assert workflows["workflows"][0]["run_mode"] == "start_workflow"

