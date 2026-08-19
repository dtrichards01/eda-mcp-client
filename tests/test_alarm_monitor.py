"""Tests for alarm-to-workflow mapping, dedupe, and workflow resolution."""

import tempfile
import time
import unittest
from pathlib import Path

from eda_mcp_client.alarm_monitor.diagnostics import (
    resolve_diagnostic_definition_name,
    resolve_diagnostic_key,
    validate_workflow_args,
)
from eda_mcp_client.alarm_monitor.mappings import (
    AlarmWorkflowRule,
    build_workflow_args_for_alarm,
    match_alarm_to_workflow,
    normalize_alarm,
)
from eda_mcp_client.alarm_monitor.state import TriggerStore


SAMPLE_WF_ROWS = [
    {
        "metadata": {"name": "oam-ping-gvk"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {
                "group": "oam.eda.nokia.com",
                "version": "v1",
                "kind": "Ping",
            },
        },
    },
    {
        "metadata": {"name": "fabrics-islping"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {
                "group": "fabrics.eda.nokia.com",
                "version": "v1",
                "kind": "IslPing",
            },
        },
    },
]


class AlarmMappingTests(unittest.TestCase):
    def test_bgp_alarm_maps_to_check_bgp(self):
        alarm = normalize_alarm(
            {
                "name": "BGP-Session-Down-peer-1",
                "severity": "critical",
                "resource": "node/leaf-1 fabric/pod-1",
                "cleared": "false",
                ".namespace.name": "eda",
            }
        )
        rule = match_alarm_to_workflow(alarm)
        self.assertIsNotNone(rule)
        assert rule is not None
        self.assertEqual(rule.workflow, "checkdefaultbgppeers")

    def test_interface_alarm_maps_to_check_interfaces(self):
        alarm = normalize_alarm(
            {
                "name": "Interface-Oper-Down-eth-1",
                "severity": "major",
                "resource": "node/leaf-2 interface/eth-1",
                "cleared": "false",
                ".namespace.name": "eda",
            }
        )
        rule = match_alarm_to_workflow(alarm)
        self.assertIsNotNone(rule)
        assert rule is not None
        self.assertEqual(rule.workflow, "checkinterfaces")

    def test_cleared_alarm_does_not_match(self):
        alarm = normalize_alarm({"name": "BGP-Down", "severity": "critical", "cleared": "true"})
        self.assertIsNone(match_alarm_to_workflow(alarm))

    def test_extract_node_and_fabric_from_resource(self):
        alarm = normalize_alarm(
            {
                "name": "ISL-Down",
                "severity": "critical",
                "resource": "fabric/pod-1 node/leaf-1",
                "cleared": "false",
                ".namespace.name": "eda",
            }
        )
        rule = match_alarm_to_workflow(alarm)
        self.assertIsNotNone(rule)
        assert rule is not None
        args = build_workflow_args_for_alarm(alarm, rule)
        self.assertEqual(args.get("namespace"), "eda")
        self.assertEqual(args.get("node"), "leaf-1")
        self.assertEqual(args.get("fabric"), "pod-1")


class WorkflowResolutionTests(unittest.TestCase):
    def test_resolve_diagnostic_key_aliases(self):
        self.assertEqual(resolve_diagnostic_key("isl-ping"), "islping")
        self.assertEqual(resolve_diagnostic_key("CheckDefaultBgpPeers"), "checkdefaultbgppeers")

    def test_resolve_definition_by_kind(self):
        self.assertEqual(
            resolve_diagnostic_definition_name("ping", SAMPLE_WF_ROWS),
            "oam-ping-gvk",
        )
        self.assertEqual(
            resolve_diagnostic_definition_name("islping", SAMPLE_WF_ROWS),
            "fabrics-islping",
        )

    def test_validate_required_inputs(self):
        missing = validate_workflow_args("islping", {"namespace": "eda"})
        self.assertIn("fabric|isls|islSelectors", missing)
        ok = validate_workflow_args("islping", {"namespace": "eda", "fabric": "pod-1"})
        self.assertEqual(ok, [])


class TriggerStoreTests(unittest.TestCase):
    def test_dedupe_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TriggerStore(Path(tmp) / "t.db")
            store.record_trigger(
                alarm_id="BGP-Down-1",
                workflow="checkdefaultbgppeers",
                namespace="eda",
                success=True,
            )
            self.assertTrue(
                store.is_in_cooldown(
                    "BGP-Down-1",
                    "checkdefaultbgppeers",
                    namespace="eda",
                    cooldown_seconds=300,
                )
            )
            self.assertFalse(
                store.is_in_cooldown(
                    "BGP-Down-1",
                    "checkdefaultbgppeers",
                    namespace="eda",
                    cooldown_seconds=0,
                )
            )

    def test_recent_triggers_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TriggerStore(Path(tmp) / "t.db")
            store.record_trigger(alarm_id="a1", workflow="ping", namespace="eda", success=True)
            time.sleep(0.01)
            store.record_trigger(alarm_id="a2", workflow="ping", namespace="eda", success=False, error="x")
            recent = store.recent_triggers(10)
            self.assertEqual(recent[0]["alarm_id"], "a2")
            self.assertEqual(recent[1]["alarm_id"], "a1")


class ConfigRuleTests(unittest.TestCase):
    def test_custom_rule_pattern(self):
        rules = [
            AlarmWorkflowRule(alarm_pattern=r"Custom.*", workflow="techsupport", severity=["critical"]),
        ]
        alarm = normalize_alarm({"name": "CustomAlarm", "severity": "critical", "cleared": "false"})
        rule = match_alarm_to_workflow(alarm, rules)
        self.assertIsNotNone(rule)
        assert rule is not None
        self.assertEqual(rule.workflow, "techsupport")


if __name__ == "__main__":
    unittest.main()
