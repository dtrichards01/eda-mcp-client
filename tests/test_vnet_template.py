"""Tests for VirtualNetwork service template and chat dedup."""

import asyncio
from unittest.mock import AsyncMock, patch

from eda_mcp_client.web.chat import (
    _trace_dry_run_success,
    _vnet_executor_payload_from_entry,
)
from eda_mcp_client.web.prompt_tools import plan_vnet_template_prefetch
from eda_mcp_client.web.service_templates.virtualnetwork_template import (
    DEFAULT_EVI_POOL,
    DEFAULT_MAC_LEARNING_ENABLED,
    DEFAULT_TUNNEL_INDEX_POOL,
    DEFAULT_VNI_POOL,
    VNET_TEMPLATE_ANNOTATION,
    VNET_TEMPLATE_ANNOTATION_VALUE,
    VirtualNetworkTemplateInput,
    build_virtualnetwork_cr,
    template_input_from_args,
    template_schema,
    validate_vnet_template,
)
from eda_mcp_client.web.workflow_executor import (
    find_pending_workflow_from_messages,
    try_apply_workflow_confirm,
)


def test_template_schema_excludes_pool_fields():
    schema = template_schema()
    hidden = {"evi_pool", "vni_pool", "tunnel_index_pool", "mac_learning_enabled", "router_type", "bd_type"}
    for section in schema.get("sections", {}).values():
        for field in section.get("fields", []):
            assert field["name"] not in hidden
    for profile in schema.get("profiles", []):
        for reqs in (profile.get("required_when_used") or {}).values():
            for req in reqs:
                assert req not in hidden


def test_mandatory_name_namespace():
    inp = VirtualNetworkTemplateInput(name="", namespace="eda")
    assert "name is required" in validate_vnet_template(inp)

def test_bd_name_required_for_l2_profiles():
    inp = VirtualNetworkTemplateInput(
        name="l2-vnet",
        namespace="eda",
        profile="l2-only",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["sel=a"],
    )
    assert any("bd_name" in e for e in validate_vnet_template(inp))
    inp.bd_name = "bd-l2-vnet"
    assert not validate_vnet_template(inp)



def test_l2_only_bridge_domain():
    inp = VirtualNetworkTemplateInput(
        name="l2-vnet",
        namespace="eda",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["eda.nokia.com/l2-vnet=vlan-bd"],
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    assert cr["metadata"]["annotations"][VNET_TEMPLATE_ANNOTATION] == VNET_TEMPLATE_ANNOTATION_VALUE
    assert len(cr["spec"]["bridgeDomains"]) == 1
    assert len(cr["spec"]["vlans"]) == 1
    assert cr["spec"]["vlans"][0]["spec"]["bridgeDomain"] == cr["spec"]["bridgeDomains"][0]["name"]
    assert not cr["spec"]["routers"]
    assert not cr["spec"]["irbInterfaces"]
    bd = cr["spec"]["bridgeDomains"][0]["spec"]
    assert bd["eviPool"] == DEFAULT_EVI_POOL
    assert bd["encapOptions"]["vxlan"]["vniPool"] == DEFAULT_VNI_POOL
    assert bd["encapOptions"]["vxlan"]["tunnelIndexPool"] == DEFAULT_TUNNEL_INDEX_POOL
    assert bd["macLearning"]["enabled"] is DEFAULT_MAC_LEARNING_ENABLED


def test_l3_requires_irb_when_bd_and_router():
    inp = VirtualNetworkTemplateInput(
        name="l3-vnet",
        namespace="eda",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=False,
    )
    assert any("irb" in e for e in validate_vnet_template(inp))


def test_full_l3_template():
    inp = VirtualNetworkTemplateInput(
        name="vnet-1",
        namespace="clab-ns",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="172.16.101.254/24",
        vlan_enabled=True,
        interface_selectors=["eda.nokia.com/vnet-1=vlan-bd-1"],
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    assert cr["spec"]["irbInterfaces"][0]["spec"]["router"] == cr["spec"]["routers"][0]["name"]
    assert cr["spec"]["irbInterfaces"][0]["spec"]["bridgeDomain"] == cr["spec"]["bridgeDomains"][0]["name"]


def test_parse_args_infers_irb():
    inp = template_input_from_args({
        "name": "vnet-a",
        "namespace": "eda",
        "bridge_domain_enabled": "true",
        "router_id": "9.9.9.9",
        "ipv4_prefix": "10.0.0.1/24",
        "interface_selectors": "sel=a",
    })
    assert inp.bridge_domain_enabled
    assert inp.router_enabled
    assert inp.irb_enabled
    assert inp.vlan_enabled


def test_plan_vnet_prefetch_virtual_network_two_words():
    calls = plan_vnet_template_prefetch(
        "create virtual network name=vnet-1 namespace=eda profile=l2-only interface_selectors=sel=a"
    )
    assert calls and calls[0]["name"] == "create_vnet_template"


def test_trace_dry_run_success_from_nested_vnet_tool_trace():
    tx_args = {"description": "dry", "dryRun": True, "crs": []}
    trace = [{
        "name": "create_vnet_template",
        "result": {
            "structuredContent": {
                "workflow_pending": {"prompt": "vnet-template", "tx_args": tx_args},
                "tool_trace": [{
                    "name": "trans-post-transaction",
                    "arguments": tx_args,
                    "result": {"structuredContent": {"transactionId": 99}},
                }],
            },
        },
    }]
    hit = _trace_dry_run_success(trace)
    assert hit and hit["tx_args"] == tx_args
    assert hit["transaction_id"] == 99


def test_vnet_executor_payload_from_entry():
    payload = {"workflow_pending": {"tx_args": {"dryRun": True}}, "reply": "ok"}
    entry = {
        "name": "create_vnet_template",
        "result": {"structuredContent": payload},
    }
    assert _vnet_executor_payload_from_entry(entry) == payload


def test_find_pending_vnet_from_assistant_message():
    prior = [
        {"role": "user", "content": "create vnet name=vnet-1 namespace=eda"},
        {
            "role": "assistant",
            "content": (
                "Dry-run submitted for VirtualNetwork **vnet-1** in namespace **eda**.\n\n"
                "Reply **confirm** to apply or adjust template args and run again."
            ),
        },
    ]
    pending = find_pending_workflow_from_messages(prior)
    assert pending
    assert pending["prompt"] == "vnet-template"
    assert pending["fabric_name"] == "vnet-1"
    assert pending["fabric_namespace"] == "eda"
    assert "tx_args" not in pending


def test_confirm_vnet_without_tx_args_does_not_apply_fabric():
    calls = []

    async def _execute(_client, tool_name, tool_args):
        calls.append((tool_name, tool_args))
        return {"structuredContent": {"transactionId": 1}}

    prior = [
        {"role": "user", "content": "create vnet name=vnet-1 namespace=eda"},
        {
            "role": "assistant",
            "content": (
                "Dry-run submitted for VirtualNetwork **vnet-1** in namespace **eda**.\n\n"
                "Reply **confirm** to apply or adjust template args and run again."
            ),
        },
        {"role": "user", "content": "confirm"},
    ]
    result = asyncio.run(
        try_apply_workflow_confirm(_execute, object(), prior, workflow_pending=None)
    )
    assert result is not None
    assert "No pending vnet transaction" in result["reply"]
    assert calls == []


def test_confirm_vnet_with_tx_args_applies_once():
    calls = []
    tx_args = {
        "description": "Create VirtualNetwork vnet-1 (template dry-run)",
        "dryRun": True,
        "crs": [{"type": {"create": {"value": {"kind": "VirtualNetwork"}}}}],
    }

    async def _execute(_client, tool_name, tool_args):
        calls.append((tool_name, dict(tool_args)))
        return {"structuredContent": {"transactionId": 42}}

    prior = [
        {"role": "user", "content": "create vnet name=vnet-1 namespace=eda"},
        {"role": "assistant", "content": "Dry-run submitted..."},
        {"role": "user", "content": "confirm"},
    ]
    workflow_pending = {
        "prompt": "vnet-template",
        "fabric_name": "vnet-1",
        "fabric_namespace": "eda",
        "tx_args": tx_args,
    }

    async def _run():
        with patch(
            "eda_mcp_client.web.workflow_executor._transaction_detail_display",
            new_callable=AsyncMock,
            return_value=None,
        ), patch(
            "eda_mcp_client.web.workflow_executor._workflow_applied_commit_hash",
            new_callable=AsyncMock,
            return_value=None,
        ):
            return await try_apply_workflow_confirm(
                _execute, object(), prior, workflow_pending=workflow_pending
            )

    result = asyncio.run(_run())
    assert result is not None
    assert result.get("workflow_pending") is None
    assert len(calls) == 1
    assert calls[0][0] == "trans-post-transaction"
    assert calls[0][1].get("dryRun") is False



def test_schema_excludes_router_type_and_global_policy():
    schema = template_schema()
    section_names = set(schema.get("sections", {}))
    assert "policy" not in section_names
    all_fields = []
    for section in schema.get("sections", {}).values():
        for field in section.get("fields", []):
            all_fields.append(field["name"])
        for field in section.get("required", []):
            all_fields.append(field["name"])
    assert "router_type" not in all_fields
    assert "bd_type" not in all_fields
    assert "filter" not in all_fields
    assert "qos" not in all_fields


def test_schema_qos_filter_per_profile():
    schema = template_schema()
    sections = schema["sections"]
    bd_fields = {f["name"] for f in sections["bridge_domain"]["fields"]}
    vlan_fields = {f["name"] for f in sections["vlan"]["fields"]}
    irb_fields = {f["name"] for f in sections["irb"]["fields"]}
    routed_fields = {f["name"] for f in sections["routed_interface"]["fields"]}
    bridge_policy_fields = {
        "bridge_filter", "bridge_qos", "bridge_egress_filter", "bridge_egress_qos",
        "bridge_interface",
    }
    vlan_policy_fields = {"vlan_filter", "vlan_qos", "vlan_egress_filter", "vlan_egress_qos"}
    irb_policy_fields = {"irb_filter", "irb_qos", "irb_egress_filter", "irb_egress_qos"}
    routed_policy_fields = {
        "routed_filter", "routed_qos", "routed_egress_filter", "routed_egress_qos",
    }
    assert not bridge_policy_fields.intersection(bd_fields)
    assert vlan_policy_fields.issubset(vlan_fields)
    assert irb_policy_fields.issubset(irb_fields)
    assert routed_policy_fields.issubset(routed_fields)


def test_l2_only_vlan_ingress_policy():
    inp = VirtualNetworkTemplateInput(
        name="l2-pol",
        namespace="eda",
        bd_name="bd-l2-pol",
        profile="l2-only",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["sel=a"],
        vlan_filter="flt-vlan",
        vlan_qos="qos-vlan",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    vlan_spec = cr["spec"]["vlans"][0]["spec"]
    assert vlan_spec["ingress"]["filters"] == ["flt-vlan"]
    assert vlan_spec["ingress"]["qosPolicies"] == ["qos-vlan"]
    assert not cr["spec"]["routers"]





def test_l2_only_vlan_egress_policy():
    inp = VirtualNetworkTemplateInput(
        name="l2-eg",
        namespace="eda",
        bd_name="bd-l2-eg",
        profile="l2-only",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["sel=a"],
        vlan_egress_filter="flt-vlan-eg",
        vlan_egress_qos="qos-vlan-eg",
    )
    assert not validate_vnet_template(inp)
    vlan_spec = build_virtualnetwork_cr(inp)["spec"]["vlans"][0]["spec"]
    assert vlan_spec["egress"]["filters"] == ["flt-vlan-eg"]
    assert vlan_spec["egress"]["qosPolicies"] == ["qos-vlan-eg"]





def test_vlan_ingress_and_egress_policy():
    inp = VirtualNetworkTemplateInput(
        name="vlan-both",
        namespace="eda",
        bd_name="bd-vlan-both",
        profile="l2-only",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["sel=a"],
        vlan_filter="flt-in",
        vlan_qos="qos-in",
        vlan_egress_filter="flt-out",
        vlan_egress_qos="qos-out",
    )
    assert not validate_vnet_template(inp)
    vlan_spec = build_virtualnetwork_cr(inp)["spec"]["vlans"][0]["spec"]
    assert vlan_spec["ingress"]["filters"] == ["flt-in"]
    assert vlan_spec["ingress"]["qosPolicies"] == ["qos-in"]
    assert vlan_spec["egress"]["filters"] == ["flt-out"]
    assert vlan_spec["egress"]["qosPolicies"] == ["qos-out"]


def _l2_irb_base(**overrides):
    base = dict(
        name="irb-vnet",
        namespace="eda",
        profile="l2-irb",
        bd_name="bd-irb-vnet",
        bridge_domain_enabled=True,
        router_enabled=True,
        irb_enabled=True,
        ipv4_prefix="172.16.1.1/24",
        vlan_enabled=True,
        interface_selectors=["sel=a"],
    )
    base.update(overrides)
    return VirtualNetworkTemplateInput(**base)


def test_l2_irb_vlan_and_irb_policies():
    inp = _l2_irb_base(
        vlan_filter="flt-vlan",
        vlan_qos="qos-vlan",
        vlan_egress_filter="flt-vlan-eg",
        vlan_egress_qos="qos-vlan-eg",
        irb_filter="flt-irb",
        irb_qos="qos-irb",
        irb_egress_filter="flt-irb-eg",
        irb_egress_qos="qos-irb-eg",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    vlan_spec = cr["spec"]["vlans"][0]["spec"]
    irb_spec = cr["spec"]["irbInterfaces"][0]["spec"]
    assert vlan_spec["ingress"]["filters"] == ["flt-vlan"]
    assert vlan_spec["ingress"]["qosPolicies"] == ["qos-vlan"]
    assert vlan_spec["egress"]["filters"] == ["flt-vlan-eg"]
    assert vlan_spec["egress"]["qosPolicies"] == ["qos-vlan-eg"]
    assert irb_spec["ingress"]["filters"] == ["flt-irb"]
    assert irb_spec["ingress"]["qosPolicies"] == ["qos-irb"]
    assert irb_spec["egress"]["filters"] == ["flt-irb-eg"]
    assert irb_spec["egress"]["qosPolicies"] == ["qos-irb-eg"]
    assert not cr["spec"]["routedInterfaces"]


def test_l3_routed_only_policies():
    inp = _l3_base(
        routed_filter="flt-routed",
        routed_qos="qos-routed",
        routed_egress_filter="flt-routed-eg",
        routed_egress_qos="qos-routed-eg",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    routed_spec = cr["spec"]["routedInterfaces"][0]["spec"]
    assert routed_spec["ingress"]["filters"] == ["flt-routed"]
    assert routed_spec["ingress"]["qosPolicies"] == ["qos-routed"]
    assert routed_spec["egress"]["filters"] == ["flt-routed-eg"]
    assert routed_spec["egress"]["qosPolicies"] == ["qos-routed-eg"]
    assert not cr["spec"].get("vlans")
    assert not cr["spec"].get("irbInterfaces")


def test_l2_irb_routed_all_attachment_policies():
    inp = VirtualNetworkTemplateInput(
        name="combo-pol",
        namespace="eda",
        bd_name="bd-combo-pol",
        profile="l2-irb-routed",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="172.16.1.1/24",
        vlan_enabled=True,
        interface_selectors=["sel=a"],
        routed_enabled=True,
        interface="fabric-if-1",
        vlan_filter="flt-vlan",
        vlan_qos="qos-vlan",
        vlan_egress_filter="flt-vlan-eg",
        vlan_egress_qos="qos-vlan-eg",
        irb_filter="flt-irb",
        irb_qos="qos-irb",
        irb_egress_filter="flt-irb-eg",
        irb_egress_qos="qos-irb-eg",
        routed_filter="flt-routed",
        routed_qos="qos-routed",
        routed_egress_filter="flt-routed-eg",
        routed_egress_qos="qos-routed-eg",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    vlan_spec = cr["spec"]["vlans"][0]["spec"]
    irb_spec = cr["spec"]["irbInterfaces"][0]["spec"]
    routed_spec = cr["spec"]["routedInterfaces"][0]["spec"]
    assert vlan_spec["ingress"]["filters"] == ["flt-vlan"]
    assert irb_spec["ingress"]["filters"] == ["flt-irb"]
    assert routed_spec["ingress"]["filters"] == ["flt-routed"]
    assert vlan_spec["egress"]["filters"] == ["flt-vlan-eg"]
    assert irb_spec["egress"]["filters"] == ["flt-irb-eg"]
    assert routed_spec["egress"]["filters"] == ["flt-routed-eg"]


if __name__ == "__main__":
    test_mandatory_name_namespace()
    test_l2_only_bridge_domain()
    test_l3_requires_irb_when_bd_and_router()
    test_full_l3_template()
    test_parse_args_infers_irb()
    test_plan_vnet_prefetch_virtual_network_two_words()
    test_trace_dry_run_success_from_nested_vnet_tool_trace()
    test_vnet_executor_payload_from_entry()
    test_find_pending_vnet_from_assistant_message()
    test_confirm_vnet_without_tx_args_does_not_apply_fabric()
    test_confirm_vnet_with_tx_args_applies_once()
    print("vnet template tests OK")

def test_router_type_hardcoded():
    inp = VirtualNetworkTemplateInput(
        name="vnet-a",
        namespace="eda",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="10.0.0.1/24",
        vlan_enabled=True,
        interface_selectors=["sel=a"],
    )
    cr = build_virtualnetwork_cr(inp)
    assert cr["spec"]["routers"][0]["spec"]["type"] == "EVPNVXLAN"


def test_bd_type_hardcoded():
    inp = VirtualNetworkTemplateInput(
        name="vnet-bd",
        namespace="eda",
        bridge_domain_enabled=True,
        vlan_enabled=True,
        interface_selectors=["sel=a"],
    )
    cr = build_virtualnetwork_cr(inp)
    assert cr["spec"]["bridgeDomains"][0]["spec"]["type"] == "EVPNVXLAN"


def test_qos_filter_legacy_args_map_to_vlan():
    inp = template_input_from_args({
        "name": "vnet-qos",
        "namespace": "eda",
        "profile": "l2-only",
        "bd_name": "bd-vnet-qos",
        "interface_selectors": "sel=a",
        "filter": "my-filter",
        "qos": "my-qos",
    })
    assert not validate_vnet_template(inp)
    vlan = build_virtualnetwork_cr(inp)["spec"]["vlans"][0]["spec"]
    assert vlan["ingress"]["filters"] == ["my-filter"]
    assert vlan["ingress"]["qosPolicies"] == ["my-qos"]




def test_qos_policy_catalog_uses_v2_api_version():
    """Ingress/EgressPolicy are qos_eda_nokia_com v2 — v1 list returns no rows on current EDA."""
    from eda_mcp_client.web.cr_catalog import CR_CATALOG

    ingress = next(c for c in CR_CATALOG if c.key == "ingresspolicy")
    egress = next(c for c in CR_CATALOG if c.key == "egresspolicy")
    assert ingress.version == "v2"
    assert egress.version == "v2"
    assert ingress.list_args()["version"] == "v2"
    assert egress.list_args()["version"] == "v2"

def test_template_schema_has_qos_filter_dropdowns():
    schema = template_schema()
    vlan_fields = {f["name"]: f for f in schema["sections"]["vlan"]["fields"]}
    assert vlan_fields["vlan_filter"]["type"] == "dropdown"
    assert vlan_fields["vlan_qos"]["options_kind"] == "qos"


def test_trans_post_dry_run_succeeded_without_transaction_id():
    from eda_mcp_client.web.workflow_executor import trans_post_dry_run_succeeded

    entry = {
        "name": "trans-post-transaction",
        "arguments": {"dryRun": True, "description": "x", "crs": []},
        "result": {"structuredContent": {"state": "complete", "success": True}},
    }
    assert trans_post_dry_run_succeeded(entry)


def test_trace_dry_run_success_without_transaction_id():
    from eda_mcp_client.web.chat import _trans_post_dry_run_from_entry

    hit = _trans_post_dry_run_from_entry({
        "name": "trans-post-transaction",
        "arguments": {"dryRun": True, "description": "x", "crs": []},
        "result": {"structuredContent": {"state": "complete", "success": True}},
    })
    assert hit and hit["tx_args"]["dryRun"] is True
    assert hit.get("transaction_id") is None


def test_trans_post_dry_run_from_entry_accepts_id():
    from eda_mcp_client.web.chat import _trans_post_dry_run_from_entry

    hit = _trans_post_dry_run_from_entry({
        "name": "trans-post-transaction",
        "arguments": {"dryRun": True, "description": "x", "crs": []},
        "result": {"structuredContent": {"id": 4242}},
    })
    assert hit and hit["transaction_id"] == 4242



def test_trans_post_dry_run_string_dryrun():
    from eda_mcp_client.web.workflow_executor import trans_post_dry_run_succeeded

    entry = {
        "name": "trans-post-transaction",
        "arguments": {"dryRun": "true", "description": "x", "crs": [{"type": {"create": {"value": {}}}}]},
        "result": {"structuredContent": {"transactionId": 99, "success": True, "state": "complete"}},
    }
    assert trans_post_dry_run_succeeded(entry)

def _l3_base(**overrides):
    base = dict(
        name="l3-vnet",
        namespace="eda",
        profile="l3-routed-only",
        router_enabled=True,
        router_id="1.2.3.4",
        routed_enabled=True,
        interface="fabric-if-1",
        ipv4_prefix="10.0.0.1/24",
    )
    base.update(overrides)
    return VirtualNetworkTemplateInput(**base)


def test_l3_static_overlay_route():
    inp = _l3_base(
        overlay_protocol="static",
        static_route_prefix="10.0.0.0/24",
        static_route_nexthop="192.168.1.1",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    sr = cr["spec"]["protocols"]["staticRoutes"][0]
    assert sr["name"] == "sr-l3-vnet"
    assert sr["spec"]["router"] == cr["spec"]["routers"][0]["name"]
    assert sr["spec"]["prefixes"] == ["10.0.0.0/24"]
    assert sr["spec"]["nexthopGroup"]["nexthops"][0]["ipPrefix"] == "192.168.1.1"


def test_l3_bgp_overlay_routing():
    inp = _l3_base(
        overlay_protocol="bgp",
        bgp_local_as=65001,
        bgp_peer_as=65002,
        bgp_peer_ip="10.0.0.2",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    router = cr["spec"]["routers"][0]["spec"]
    assert router["bgp"]["enabled"] is True
    assert router["bgp"]["autonomousSystem"] == 65001
    bgp = cr["spec"]["protocols"]["bgp"]
    peer = bgp["bgpPeers"][0]
    assert peer["spec"]["peerIP"] == "10.0.0.2"
    assert peer["spec"]["peerAS"]["autonomousSystem"] == 65002
    assert peer["spec"]["interface"] == cr["spec"]["routedInterfaces"][0]["name"]


def test_l3_ospf_overlay_routing():
    inp = _l3_base(overlay_protocol="ospf", ospf_area_id="0.0.0.1")
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    inst = cr["spec"]["protocols"]["ospf"][0]
    assert inst["spec"]["enabled"] is True
    assert inst["spec"]["version"] == "OSPFv2"
    assert inst["ospfAreas"][0]["spec"]["areaID"] == "0.0.0.1"
    assert inst["ospfInterfaces"][0]["spec"]["interface"] == cr["spec"]["routedInterfaces"][0]["name"]


def test_l3_static_overlay_requires_prefix():
    inp = _l3_base(overlay_protocol="static", static_route_nexthop="1.1.1.1")
    assert any("static_route_prefix" in e for e in validate_vnet_template(inp))



def test_l2_irb_routed_full_template():
    inp = VirtualNetworkTemplateInput(
        name="combo-vnet",
        namespace="eda",
        bd_name="bd-combo-vnet",
        profile="l2-irb-routed",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="172.16.1.1/24",
        vlan_enabled=True,
        interface_selectors=["eda.nokia.com/combo=vlan-bd"],
        routed_enabled=True,
        interface="fabric-if-1",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    assert len(cr["spec"]["bridgeDomains"]) == 1
    assert len(cr["spec"]["routers"]) == 1
    assert len(cr["spec"]["irbInterfaces"]) == 1
    assert len(cr["spec"]["vlans"]) == 1
    assert len(cr["spec"]["routedInterfaces"]) == 1
    assert not cr["spec"]["bridgeInterfaces"]
    assert cr["spec"]["irbInterfaces"][0]["spec"]["router"] == cr["spec"]["routers"][0]["name"]
    assert cr["spec"]["routedInterfaces"][0]["spec"]["interface"] == "fabric-if-1"


def test_l2_irb_routed_requires_routed_interface():
    inp = VirtualNetworkTemplateInput(
        name="combo-miss",
        namespace="eda",
        bd_name="bd-combo-miss",
        profile="l2-irb-routed",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="10.0.0.1/24",
        vlan_enabled=True,
        interface_selectors=["sel=a"],
    )
    assert any("interface is required" in e for e in validate_vnet_template(inp))


def test_l2_irb_routed_static_overlay_route():
    inp = VirtualNetworkTemplateInput(
        name="combo-static",
        namespace="eda",
        bd_name="bd-combo-static",
        profile="l2-irb-routed",
        bridge_domain_enabled=True,
        router_enabled=True,
        router_id="1.2.3.4",
        irb_enabled=True,
        ipv4_prefix="10.0.0.1/24",
        vlan_enabled=True,
        interface_selectors=["sel=a"],
        routed_enabled=True,
        interface="fabric-if-1",
        overlay_protocol="static",
        static_route_prefix="10.0.0.0/24",
        static_route_nexthop="192.168.1.1",
    )
    assert not validate_vnet_template(inp)
    cr = build_virtualnetwork_cr(inp)
    assert "staticRoutes" in cr["spec"]["protocols"]


def test_vnet_profiles_include_l2_irb_routed():
    ids = {p["id"] for p in template_schema()["profiles"]}
    assert "l2-irb-routed" in ids


def test_overlay_routing_schema_l3_and_l2_irb_routed():
    schema = template_schema()
    assert "overlay_routing" in schema["sections"]
    overlay = schema["sections"]["overlay_routing"]
    assert set(overlay["profiles"]) == {"l3-routed-only", "l2-irb-routed"}
    names = {f["name"] for f in overlay["fields"]}
    assert "overlay_protocol" in names
    assert schema["sections"]["overlay_routing"]["fields"][0]["enum"] == [
        "none", "static", "bgp", "ospf"
    ]

