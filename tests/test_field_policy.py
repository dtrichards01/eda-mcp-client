"""Tests for template field-level RBAC."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eda_mcp_client.web.field_policy import (
    FieldPolicyError,
    annotate_schema,
    enforce_writable_args,
    field_policy_enabled,
    resolve_editable_fields,
)


class TestFieldPolicy(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = """
templates:
  virtualnetwork:
    groups:
      default:
        editable: ["*"]
      eda-operator:
        editable: [profile, name, namespace, vlan_id]
      eda-admin:
        editable: "*"
"""

    def test_disabled_without_env_or_file(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EDA_FIELD_POLICY_ENABLED", None)
            with patch("eda_mcp_client.web.field_policy.policy_path") as mock_path:
                mock_path.return_value = Path("/nonexistent/field_policies.yaml")
                with patch("eda_mcp_client.web.field_policy.web_auth_enabled", return_value=False):
                    self.assertFalse(field_policy_enabled())
                    self.assertEqual(resolve_editable_fields("virtualnetwork", []), ["*"])

    def test_operator_vlan_only(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write(self.policy)
            policy_file = fh.name
        try:
            with patch.dict(os.environ, {"EDA_FIELD_POLICY_ENABLED": "true", "EDA_WEB_AUTH": "true"}, clear=False):
                with patch("eda_mcp_client.web.field_policy.policy_path", return_value=Path(policy_file)):
                    with patch("eda_mcp_client.web.field_policy._POLICY_CACHE", None):
                        with patch("eda_mcp_client.web.field_policy._POLICY_MTIME", None):
                            editable = resolve_editable_fields("virtualnetwork", ["eda-operator"])
                            self.assertIn("vlan_id", editable)
                            self.assertNotIn("irb_filter", editable)
        finally:
            Path(policy_file).unlink(missing_ok=True)

    def test_admin_wildcard(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write(self.policy)
            policy_file = fh.name
        try:
            with patch.dict(os.environ, {"EDA_FIELD_POLICY_ENABLED": "true"}, clear=False):
                with patch("eda_mcp_client.web.field_policy.policy_path", return_value=Path(policy_file)):
                    with patch("eda_mcp_client.web.field_policy._POLICY_CACHE", None):
                        with patch("eda_mcp_client.web.field_policy._POLICY_MTIME", None):
                            self.assertEqual(resolve_editable_fields("virtualnetwork", ["eda-admin"]), ["*"])
        finally:
            Path(policy_file).unlink(missing_ok=True)

    def test_enforce_rejects_non_editable(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write(self.policy)
            policy_file = fh.name
        try:
            with patch.dict(os.environ, {"EDA_FIELD_POLICY_ENABLED": "true", "EDA_WEB_AUTH": "true"}, clear=False):
                with patch("eda_mcp_client.web.field_policy.policy_path", return_value=Path(policy_file)):
                    with patch("eda_mcp_client.web.field_policy._POLICY_CACHE", None):
                        with patch("eda_mcp_client.web.field_policy._POLICY_MTIME", None):
                            args = {"profile": "l2-only", "name": "v1", "namespace": "eda", "vlan_id": "100", "irb_filter": "f1"}
                            with self.assertRaises(FieldPolicyError):
                                enforce_writable_args("virtualnetwork", args, ["eda-operator"])
                            safe = enforce_writable_args(
                                "virtualnetwork",
                                {"profile": "l2-only", "name": "v1", "namespace": "eda", "vlan_id": "100"},
                                ["eda-operator"],
                            )
                            self.assertEqual(safe["vlan_id"], "100")
                            self.assertNotIn("irb_filter", safe)
        finally:
            Path(policy_file).unlink(missing_ok=True)

    def test_annotate_schema_marks_read_only(self) -> None:
        schema = {
            "sections": {
                "metadata": {"required": [{"name": "name"}, {"name": "vlan_id"}]},
                "irb": {"fields": [{"name": "irb_filter"}]},
            }
        }
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write(self.policy)
            policy_file = fh.name
        try:
            with patch.dict(os.environ, {"EDA_FIELD_POLICY_ENABLED": "true", "EDA_WEB_AUTH": "true"}, clear=False):
                with patch("eda_mcp_client.web.field_policy.policy_path", return_value=Path(policy_file)):
                    with patch("eda_mcp_client.web.field_policy._POLICY_CACHE", None):
                        with patch("eda_mcp_client.web.field_policy._POLICY_MTIME", None):
                            out = annotate_schema("virtualnetwork", schema, ["eda-operator"])
                            irb = out["sections"]["irb"]["fields"][0]
                            vlan = out["sections"]["metadata"]["required"][1]
                            self.assertTrue(vlan["editable"])
                            self.assertFalse(irb["editable"])
                            self.assertTrue(out["field_policy"]["enabled"])
        finally:
            Path(policy_file).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
