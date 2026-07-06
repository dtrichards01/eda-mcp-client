"""Execute MCP workflow prompts via the chat agent (not just render templates)."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.tool_router import LOCAL_ONLY_TOOLS

WORKFLOW_MODE_APPENDIX = """

**WORKFLOW EXECUTION MODE**
You must EXECUTE this MCP workflow using tools — do not echo instructions back.
- Discover missing parameters from the cluster (TopoNodes, TopoLinks, pools, namespaces).
- Use list_eda_resources, get_eda_cr, resources-counts, list-custom-resource-names, get-custom-resource-schema.
- Use list-eda-resources and get-eda-resource when the workflow prefers them.
- Use trans-post-transaction for creates/updates; dry-run first when instructed.
- Call trans-post-transaction with dryRun=true **at most once** per session; if a dry-run is already in the tool trace, summarize it and ask for confirm instead of posting again.
- Ask the user to confirm before applying mutating changes after a dry-run.
- Finish with a concrete summary: names, namespaces, transaction IDs, status, allocations.
"""


TRANS_POST_TRANSACTION_GUIDE = """
## trans-post-transaction (REQUIRED SHAPE)
Always call with exactly these top-level fields:
- `description` (string) — e.g. "Create fabric test (dry-run)"
- `dryRun` (boolean) — **true** for dry-run first, **false** only after user confirms
- `crs` (array) — each item has `type.create.value` holding the full Fabric CR

**Dry-run example (create Fabric):**
```json
{
  "description": "Create fabric test (dry-run)",
  "dryRun": true,
  "crs": [
    {
      "type": {
        "create": {
          "value": {
            "apiVersion": "fabrics.eda.nokia.com/v1",
            "kind": "Fabric",
            "metadata": {"name": "test", "namespace": "eda"},
            "spec": {
              "leafs": {"leafNodeSelectors": ["<from TopoNode labels>"]},
              "spines": {"spineNodeSelectors": ["<from TopoNode labels>"]},
              "interSwitchLinks": {
                "linkSelectors": ["<from TopoLink labels>"],
                "poolIPv4": "<SubnetAllocationPool name>"
              },
              "systemPoolIPv4": "<IPAllocationPool name>",
              "underlayProtocol": {"protocols": ["ebgp"], "bgp": {"asnPool": "<IndexAllocationPool name>"}},
              "overlayProtocol": {"protocol": "ebgp"}
            }
          }
        }
      }
    }
  ]
}
```
Never call trans-post-transaction without crs, description, and dryRun.
"""

CREATE_FABRIC_APPENDIX = """
## create-fabric workflow steps
1. Discover namespace, TopoNode/TopoLink selectors, and pools (already prefetched when possible).
2. Call get-custom-resource-schema for kind=fabric if spec fields are unclear.
3. Build the Fabric CR spec from discovered values.
4. Call trans-post-transaction with dryRun=true and the crs array (see guide above).
5. Summarize dry-run result and ask user to confirm.
6. Call trans-post-transaction again with dryRun=false after confirmation.
"""



TRANS_GET_RESULT_GUIDE = """
## Transaction result tools (REQUIRED: transactionId)
After trans-post-transaction, use the returned transaction ID with:
- `trans-get-summary-result` — `{"transactionId": 4035}`
- `trans-get-result-execution-v3` — full execution detail
- `trans-get-result-intents-run` — intent run detail
`transactionId` must be a positive integer (not a string).
"""

DEPLOY_FABRIC_APPENDIX = """
## deploy-fabric workflow steps
1. Use prefetched cluster discovery and the Fabric App documentation (eda://docs/fabric).
2. Call get-custom-resource-schema with `{"name": "fabric"}` if spec fields are unclear.
3. Build the Fabric CR from docs + discovered pools/selectors.
4. Call trans-post-transaction with dryRun=true (see trans-post-transaction guide).
5. Summarize dry-run; ask user to confirm.
6. Call trans-post-transaction with dryRun=false after confirmation.
7. Check fabric status and summarize allocations.
"""

ROTATE_NODE_CERTIFICATE_GUIDE = """
## rotate-node-certificate (REQUIRED SHAPE)
Call the `rotate-node-certificate` tool with a full RotateCertificate CR (not trans-post-transaction):
```json
{
  "apiVersion": "bootstrap.eda.nokia.com/v1",
  "kind": "RotateCertificate",
  "metadata": {
    "name": "rotate-a1b2c3d4",
    "namespace": "eda"
  },
  "spec": {
    "nodes": ["leaf-1"]
  }
}
```
- **metadata.name** must be randomized (do not reuse names).
- **spec.nodes** — list of TopoNode names (discover via list_eda_toponodes / get-eda-resource).
- Alternatively use **spec.nodeSelectors** from TopoNode labels.
"""

ROTATE_NODE_CERTIFICATE_APPENDIX = """
## rotate-node-certificate workflow steps
1. Resolve node name and namespace (ask user if ambiguous).
2. Verify TopoNode exists via get-eda-resource or list_eda_toponodes.
3. Call rotate-node-certificate with a new randomized metadata.name.
4. Summarize rotation result / status.
"""

GET_CUSTOM_RESOURCE_SCHEMA_GUIDE = """
## get-custom-resource-schema
Requires `name` only (lowercase CR kind), e.g. `{"name": "fabric"}`, `{"name": "rotatecertificate"}`.
Do not pass group/version/kind — use `name`.
"""

WORKFLOW_DISCOVERY_BY_PROMPT: dict[str, list[dict[str, Any]]] = {
    "create-fabric": [
        {"name": "list_eda_toponodes", "arguments": {}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "topolink"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "subnetallocationpool"}},
        {"name": "get-custom-resource-schema", "arguments": {"name": "fabric"}},
        {"name": "resources-counts", "arguments": {}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "ipallocationpool"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "indexallocationpool"}},
    ],
    "deploy-fabric": [
        {"name": "list_eda_toponodes", "arguments": {}},
        {"name": "resources-counts", "arguments": {}},
        {"name": "get-custom-resource-schema", "arguments": {"name": "fabric"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "ipallocationpool"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "subnetallocationpool"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "indexallocationpool"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "fabric"}},
    ],
    "rotate-node-certificate": [
        {"name": "list_eda_toponodes", "arguments": {}},
        {"name": "get-custom-resource-schema", "arguments": {"name": "rotatecertificate"}},
        {"name": "list_eda_resources", "arguments": {"resource_type": "rotatecertificate"}},
    ],
}


def discovery_calls_for(prompt_name: str) -> list[dict[str, Any]]:
    return list(WORKFLOW_DISCOVERY_BY_PROMPT.get(prompt_name, WORKFLOW_DISCOVERY_CALLS))

WORKFLOW_EXTRA_MCP = {
    "trans-post-transaction",
    "trans-get-summary-result",
    "trans-get-result-execution-v3",
    "trans-get-result-intents-run",
    "rotate-node-certificate",
    "get-custom-resource-schema",
    "list-custom-resource-names",
    "resources-counts",
    "get-eda-resource",
    "list-eda-resources",
    "get-diagnostic-results",
    "list-deviations",
}
WORKFLOW_DISCOVERY_CALLS: list[dict[str, Any]] = [
    {"name": "list_eda_toponodes", "arguments": {}},
    {"name": "list_eda_resources", "arguments": {"resource_type": "topolink"}},
    {"name": "list_eda_resources", "arguments": {"resource_type": "subnetallocationpool"}},
    {"name": "get-custom-resource-schema", "arguments": {"name": "fabric"}},
    {"name": "resources-counts", "arguments": {}},
    {"name": "list_eda_resources", "arguments": {"resource_type": "ipallocationpool"}},
    {"name": "list_eda_resources", "arguments": {"resource_type": "indexallocationpool"}},
]


def summarize_discovery_result(tool_name: str, result: Any) -> str:
    """Compact text for workflow system prompt injection."""
    if isinstance(result, dict) and result.get("isError"):
        return f"- **{tool_name}**: error (see tool trace)"
    if isinstance(result, dict) and result.get("_agent_summary"):
        note = result.get("note") or ""
        total = result.get("total_count")
        preview = result.get("preview") or []
        lines = [f"- **{tool_name}**: {note or f'{total} item(s)'}"]
        for row in preview[:5]:
            if isinstance(row, dict):
                name = row.get("name") or row.get("kind") or "—"
                ns = row.get("namespace") or ""
                lines.append(f"  - `{name}`" + (f" (ns: {ns})" if ns else ""))
        return "\n".join(lines)
    if isinstance(result, dict):
        sc = result.get("structuredContent") or result
        if isinstance(sc, dict):
            if "data" in sc and isinstance(sc["data"], list):
                return f"- **{tool_name}**: {len(sc['data'])} resource(s)"
            keys = list(sc.keys())[:8]
            return f"- **{tool_name}**: " + ", ".join(f"{k}={sc[k]!r}"[:60] for k in keys)
    return f"- **{tool_name}**: loaded"





def format_workflow_prompt(prompt_result: dict[str, Any]) -> str:
    lines: list[str] = []
    if prompt_result.get("description"):
        lines.append(str(prompt_result["description"]))
    if prompt_result.get("arguments"):
        lines.append("**Provided arguments:**")
        for key, val in prompt_result["arguments"].items():
            lines.append(f"- `{key}` = `{val}`")
    for msg in prompt_result.get("messages") or []:
        role = str(msg.get("role") or "user").title()
        text = str(msg.get("text") or msg.get("content") or "").strip()
        if text:
            lines.append(f"\n### {role}\n{text}")
    return "\n".join(lines).strip()


def mcp_tools_to_openai_workflow(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expose MCP mutation/discovery tools needed by workflow prompts."""
    out: list[dict[str, Any]] = []
    skip = (LOCAL_ONLY_TOOLS | {"eql"}) - WORKFLOW_EXTRA_MCP
    for tool in tools:
        name = tool["name"]
        if name in skip:
            continue
        schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
        desc = (tool.get("description") or tool.get("title") or name)
        if name == "trans-post-transaction":
            desc = (
                "Runs a transaction. REQUIRED top-level: crs (array), description (string), dryRun (bool). "
                "Each crs[] item: {type: {create: {value: {apiVersion, kind, metadata, spec}}}}. "
                "Always dryRun=true first, then false after user confirms."
            )
        elif name in {
            "trans-get-summary-result",
            "trans-get-result-execution-v3",
            "trans-get-result-intents-run",
        }:
            desc = "REQUIRED: transactionId (positive integer). Example: {\"transactionId\": 4035}"
        elif name == "get-custom-resource-schema":
            desc = 'REQUIRED: name (lowercase CR kind). Example: {"name": "fabric"}'
        elif name == "rotate-node-certificate":
            desc = (
                "Rotate a node certificate. REQUIRED: apiVersion, kind, metadata, spec. "
                "Use apiVersion=bootstrap.eda.nokia.com/v1, kind=RotateCertificate, "
                "randomized metadata.name, spec.nodes=[node names]."
            )
        desc = desc[:2000]
        out.append({
            "type": "function",
            "function": {"name": name, "description": desc, "parameters": schema},
        })
    return out


def build_workflow_tool_catalog(
    local_tools: list[dict[str, Any]],
    mcp_tools: list[dict[str, Any]],
    *,
    enable_web: bool,
    web_tools: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    catalog = list(local_tools) + mcp_tools_to_openai_workflow(mcp_tools)
    if enable_web:
        catalog.extend(web_tools)
    return catalog


def workflow_appendix_for(prompt_name: str) -> str:
    extra = (
        TRANS_POST_TRANSACTION_GUIDE
        + "\n"
        + TRANS_GET_RESULT_GUIDE
        + "\n"
        + GET_CUSTOM_RESOURCE_SCHEMA_GUIDE
    )
    if prompt_name == "create-fabric":
        extra += "\n" + CREATE_FABRIC_APPENDIX
    elif prompt_name == "deploy-fabric":
        extra += "\n" + DEPLOY_FABRIC_APPENDIX
    elif prompt_name == "rotate-node-certificate":
        extra += "\n" + ROTATE_NODE_CERTIFICATE_GUIDE + "\n" + ROTATE_NODE_CERTIFICATE_APPENDIX
    return extra
