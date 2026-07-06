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
    hidden = {"evi_pool", "vni_pool", "tunnel_index_pool", "mac_learning_enabled"}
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
