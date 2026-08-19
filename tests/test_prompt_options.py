"""Tests for prompt form dropdown option helpers."""
from eda_mcp_client.web.prompt_options import parse_node_options, suggest_namespace


def test_parse_node_options_nested_spec():
    rows = [
        {"name": "leaf-1", "spec": {"operatingSystem": "srl"}},
        {"name": "dc-gw-1", "spec": {"operatingSystem": "sros"}},
    ]
    opts = parse_node_options(rows)
    assert [o["value"] for o in opts] == ["dc-gw-1", "leaf-1"]
    assert "(srl)" in opts[1]["label"]


def test_suggest_namespace_prefers_clab():
    names = ["eda", "clab-3-tier-leaf-spine-dcgw", "fabric-dc2"]
    assert suggest_namespace(names) == "clab-3-tier-leaf-spine-dcgw"
    assert suggest_namespace(names, preferred="eda") == "eda"
