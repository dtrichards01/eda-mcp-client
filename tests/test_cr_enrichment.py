"""Tests for virtualnetwork CR enrichment (mocked MCP)."""
import pytest

from eda_mcp_client.web.cr_enrichment import append_enrichment_sections, enrich_cr_detail


class MockMcp:
    def __init__(self, responses: dict[tuple[str, str], dict]):
        self.responses = responses
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, tool: str, args: dict):
        self.calls.append((tool, args))
        if tool == "eql":
            eql = args.get("eql", "")
            for key, val in self.responses.items():
                if key[0] == "eql" and key[1] in eql:
                    return {"structuredContent": {"data": val}}
            return {"structuredContent": {"data": []}}
        kind = args.get("kind", "")
        name = args.get("name", "")
        return {"structuredContent": {"data": [self.responses.get((kind, name), {})]}}


@pytest.mark.asyncio
async def test_enrich_virtualnetwork_merges_sections():
    vnet = {
        "kind": "VirtualNetwork",
        "metadata": {"name": "vnet-1"},
        "spec": {
            "bridgeDomains": [{"name": "bd-1", "spec": {"eviPool": "evi-pool", "encapOptions": {"vxlan": {"vniPool": "vni-pool"}}}}],
            "routers": [{"name": "router-1", "spec": {"eviPool": "evi-pool"}}],
        },
    }
    mock = MockMcp({
        ("bridgedomain", "bd-1"): {"kind": "BridgeDomain", "name": "bd-1", "status": {"vni": 200}},
        ("bridgedomainstate", "bd-1"): {"kind": "BridgeDomainState", "name": "bd-1", "spec": {"evi": 101}},
        ("router", "router-1"): {"kind": "Router", "name": "router-1", "status": {"vni": 201}},
        ("routerstate", "router-1"): {"kind": "RouterState", "name": "router-1", "spec": {"evi": 100}},
        ("eql", "bd-bd-1"): [
            {"key": "bd-bd-1", "allocation": "101", ".namespace.allocations.v1.template.name": "evi-pool", ".namespace.allocations.type": "Index"},
            {"key": "bd-bd-1", "allocation": "200", ".namespace.allocations.v1.template.name": "vni-pool", ".namespace.allocations.type": "Index"},
        ],
        ("eql", "rtr-router-1"): [
            {"key": "rtr-router-1", "allocation": "100", ".namespace.allocations.v1.template.name": "evi-pool", ".namespace.allocations.type": "Index"},
        ],
    })
    sections = await enrich_cr_detail(vnet, "virtualnetwork", "vnet-1", mock)
    assert "vni" in sections and "200" in sections["vni"]
    assert "evi" in sections and "101" in sections["evi"]
    assert "pools" in sections and "evi-pool" in sections["pools"]
    assert "allocations" in sections and "bd-bd-1" in sections["allocations"]
    merged = append_enrichment_sections("# Report\n", sections)
    assert "## Related VNI" in merged
    assert "## Related EVI" in merged
    assert "## Pools" in merged
    assert "## Allocations" in merged
