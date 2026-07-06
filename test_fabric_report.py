"""Test fabric CR detail reporting."""
from eda_mcp_client.web.cr_report import render_cr_report
from eda_mcp_client.web.formatters import format_tool_display

# Sample from real pod-1 fabric CR (user report)
cr = {
    "apiVersion": "fabrics.eda.nokia.com/v1",
    "kind": "Fabric",
    "metadata": {
        "labels": {"eda.nokia.com/fabric": "pod-1"},
        "name": "pod-1",
        "namespace": "clab-3-tier-leaf-spine-dcgw",
    },
    "spec": {
        "fabricSelectors": [],
        "interSwitchLinks": {
            "linkSelectors": ["eda.nokia.com/role=interSwitch"],
            "poolIPv6": "eda-isl-ipv6",
        },
        "leafs": {
            "leafNodeSelectors": [
                "eda.nokia.com/role=leaf,eda.nokia.com/fabric=pod-1"
            ],
        },
        "overlayProtocol": {
            "bfd": {
                "desiredMinTransmitIntMs": 1000,
                "detectionMultiplier": 3,
                "enabled": True,
                "requiredMinEchoReceiveIntMs": 1000,
                "requiredMinReceiveIntMs": 1000,
            },
            "bgp": {
                "autonomousSystem": 65401,
                "clusterID": "1.1.1.1",
                "rrClientNodeSelectors": [
                    "eda.nokia.com/role=leaf",
                    "eda.nokia.com/role=spine",
                ],
                "rrNodeSelectors": ["eda.nokia.com/role=dcgw"],
            },
            "protocol": "IBGP",
        },
        "spines": {
            "spineNodeSelectors": [
                "eda.nokia.com/role=spine,eda.nokia.com/fabric=pod-1"
            ],
        },
        "superSpines": {
            "asnPool": "asn-pool",
            "superSpineNodeSelectors": [
                "eda.nokia.com/role=dcgw,eda.nokia.com/fabric=pod-1"
            ],
        },
        "systemPoolIPv4": "systemipv4-pool",
        "systemPoolIPv6": "systemipv6-pool",
        "underlayProtocol": {
            "bfd": {
                "desiredMinTransmitIntMs": 1000,
                "detectionMultiplier": 3,
                "enabled": True,
                "requiredMinEchoReceiveIntMs": 1000,
                "requiredMinReceiveIntMs": 1000,
            },
            "bgp": {"asnPool": "asn-pool"},
            "protocols": ["EBGP"],
        },
    },
    "status": {
        "borderLeafNodes": [],
        "lastChangeTime": "2026-06-29T10:25:07.000Z",
        "leafNodes": [
            {
                "node": "leaf-2",
                "operatingSystem": "srl",
                "operatingSystemVersion": "26.3.1",
                "underlayAutonomousSystem": 100,
            },
            {
                "node": "leaf-3",
                "operatingSystem": "srl",
                "operatingSystemVersion": "26.3.1",
                "underlayAutonomousSystem": 110,
            },
        ],
        "spineNodes": [
            {
                "node": "spine-1",
                "operatingSystem": "srl",
                "operatingSystemVersion": "26.3.1",
                "underlayAutonomousSystem": 109,
            }
        ],
        "superSpineNodes": [
            {
                "node": "dc-gw-1",
                "operatingSystem": "sros",
                "operatingSystemVersion": "25.10.r1",
                "underlayAutonomousSystem": 108,
            }
        ],
    },
}

md, summary = render_cr_report(cr, kind="Fabric")
print("SUMMARY:", summary)
print(md)
print("---CHECKS---")
checks = [
    "Leaf nodes",
    "leaf-2",
    "Spine nodes",
    "spine-1",
    "65401",
    "Cluster Id",
    "asn-pool",
    "Overlay configuration",
    "Underlay configuration",
    "Leafs",
    "Leaf node selectors",
    "Spines",
    "Spine Node Selectors",
    "Super-spines",
    "Inter-switch links",
    "eda-isl-ipv6",
    "systemipv4-pool",
]
failed = []
for term in checks:
    found = term in md or term.lower() in md.lower()
    status = "OK" if found else "MISSING"
    print(f"{term!r}: {status}")
    if not found:
        failed.append(term)

result = {"structuredContent": {"data": [cr]}, "kind": "fabric", "name": "pod-1"}
d = format_tool_display("get_eda_cr", result)
assert "leaf-2" in d["markdown"]
assert "65401" in d["markdown"]
assert "Leaf node selectors" in d["markdown"]
print("format_tool_display OK")

if failed:
    raise SystemExit(f"FAILED checks: {failed}")
print("ALL OK")
