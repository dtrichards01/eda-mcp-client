"""Tests for drill-down metadata and resource_type on components."""
import unittest

from eda_mcp_client.web.fabrics_overview import build_fabric_groups
from eda_mcp_client.web.resource_detail import format_resource_detail_cards
from eda_mcp_client.web.resource_status import metadata_chips
from eda_mcp_client.web.services_overview import COMPONENT_RESOURCE_TYPES, _resource_type_for_kind, group_overview_rows


class TestDrilldown(unittest.TestCase):
    def test_metadata_chips(self):
        cr = {
            "metadata": {"creationTimestamp": "2026-01-01T00:00:00Z", "resourceVersion": "42"},
            "status": {"lastChangeTime": "2026-01-02T12:00:00Z"},
        }
        chips = metadata_chips(cr)
        labels = {c["label"] for c in chips}
        self.assertIn("creation Timestamp", labels)
        self.assertIn("resource Version", labels)

    def test_detail_includes_metadata_section(self):
        cr = {
            "metadata": {"name": "peer-1", "namespace": "eda", "creationTimestamp": "2026-01-01T00:00:00Z"},
            "kind": "DefaultBGPPeer",
            "status": {"sessionState": "established"},
            "spec": {"node": "leaf-1"},
        }
        disp = format_resource_detail_cards(cr, "DefaultBGPPeer")
        titles = [s["title"] for s in disp["sections"]]
        self.assertIn("Metadata", titles)

    def test_fabric_component_resource_type(self):
        fabrics = [{"metadata": {"name": "pod-1", "namespace": "eda"}, "status": {}}]
        subs = {"defaultbgppeer": [{"metadata": {"name": "peer-1", "labels": {"eda.nokia.com/fabric": "pod-1"}}, "status": {"sessionState": "up"}}]}
        groups = build_fabric_groups(fabrics, {}, subs)
        comp = groups[0]["components"][0]
        self.assertEqual(comp["resource_type"], "defaultbgppeer")

    def test_service_kind_mapping(self):
        self.assertEqual(_resource_type_for_kind("BridgeDomain"), "bridgedomain")
        self.assertEqual(_resource_type_for_kind("RoutedInterface"), "routedinterface")

    def test_service_group_has_resource_type(self):
        rows = [{
            "service": "vnet-1", "namespace": "eda", "profile": "l3",
            "kind": "Router", "component": "rtr-1", "detail": "—",
            "vlan_id": "—", "evi": "100", "vni": "200",
        }]
        vnets, _ = group_overview_rows(rows)
        self.assertEqual(vnets[0]["components"][0]["resource_type"], "router")


if __name__ == "__main__":
    unittest.main()
