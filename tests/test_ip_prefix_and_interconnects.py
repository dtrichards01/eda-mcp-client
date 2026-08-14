"""Smoke tests for IP-prefix catalog + interconnect overview routing."""
from __future__ import annotations

import unittest

from eda_mcp_client.web.ip_prefix_catalog import (
    is_ip_prefix_catalog_query,
    ip_prefix_catalog_suggestions,
    list_entries,
)
from eda_mcp_client.web.interconnects_overview import (
    build_interconnect_card,
    is_interconnects_overview_query,
    parse_interconnects_overview_filters,
)
from eda_mcp_client.web.query_resolver import resolve_prefetch_calls
from eda_mcp_client.web.chat import try_ip_prefix_catalog_reply


class TestIpPrefixCatalog(unittest.TestCase):
    def test_query_match(self):
        self.assertTrue(is_ip_prefix_catalog_query("show ip prefixes"))
        self.assertTrue(is_ip_prefix_catalog_query("ip-prefix catalog"))

    def test_suggestions_use_afi_safi_and_sros_state(self):
        sugs = ip_prefix_catalog_suggestions("show ip prefixes")
        self.assertGreaterEqual(len(sugs), 20)
        eqls = " ".join(s["eql"] for s in sugs)
        self.assertIn("afi-safi", eqls)
        self.assertIn(".sros.state", eqls)
        self.assertIn("ip-prefix-route", eqls)
        self.assertIn("tunnel-table", eqls)
        # no legacy broken SRL EVPN path without afi-safi
        for s in sugs:
            if "bgp-rib" in s["eql"] and "evpn" in s["eql"] and "srl" in s["eql"]:
                self.assertIn("afi-safi", s["eql"])

    def test_chat_reply(self):
        reply = try_ip_prefix_catalog_reply("show ip prefixes")
        self.assertIsNotNone(reply)
        self.assertGreaterEqual(len(reply["eql_suggestions"]), 20)
        self.assertIn("EQL", reply["reply"])

    def test_store_has_platforms(self):
        plats = {e["platform"] for e in list_entries()}
        self.assertTrue({"srl", "sros"} <= plats)


class TestInterconnectOverview(unittest.TestCase):
    def test_query_and_filters(self):
        self.assertTrue(is_interconnects_overview_query("show interconnects"))
        self.assertEqual(parse_interconnects_overview_filters("show router interconnects").kind, "router")
        self.assertEqual(
            parse_interconnects_overview_filters("show bridge domain interconnects").kind,
            "bridgedomain",
        )

    def test_dci_phrase_both_kinds(self):
        for q in ("show me dci", "show dci", "show DCI interconnects", "list dci"):
            self.assertTrue(is_interconnects_overview_query(q), q)
            self.assertIsNone(parse_interconnects_overview_filters(q).kind, q)
        calls = resolve_prefetch_calls("show me dci", [])
        self.assertTrue(calls)
        self.assertEqual(calls[0]["arguments"]["view"], "interconnects_overview")
        self.assertNotIn("kind", calls[0]["arguments"].get("filters") or {})

    def test_prefetch(self):
        calls = resolve_prefetch_calls("show router interconnects", [])
        self.assertTrue(calls)
        self.assertEqual(calls[0]["arguments"]["view"], "interconnects_overview")
        self.assertEqual(calls[0]["arguments"]["filters"].get("kind"), "router")

    def test_card_build(self):
        cr = {
            "metadata": {"name": "router-interconnect-vnet-1", "namespace": "ns"},
            "spec": {
                "routerRef": {"name": "router-1"},
                "interconnectBGPInstance": {
                    "controlPlane": "EVPN",
                    "encapsulation": "MPLS",
                    "evi": 1000,
                    "importTarget": "target:101:101",
                    "exportTarget": "target:100:100",
                },
                "nodeSelectors": ["eda.nokia.com/dci=dc-1"],
            },
            "status": {"operationalState": "Up", "nodes": ["dc-gw-1", "dc-gw-2"]},
        }
        card = build_interconnect_card(cr, kind_label="RouterInterconnect", family="router")
        self.assertEqual(card["ref"], "router-1")
        self.assertEqual(card["evi"], "1000")
        self.assertIn("compare_summary", card)
        self.assertEqual(card["resource_type"], "routerinterconnect")
        self.assertTrue(card["compare_key"].startswith("RouterInterconnect:"))


if __name__ == "__main__":
    unittest.main()
