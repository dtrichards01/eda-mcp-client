"""Chat agent: LLM with EDA MCP tools and external web sources."""

from __future__ import annotations

import json
from builtins import BaseExceptionGroup
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

from eda_mcp_client.client import EdaMcpClient
from eda_mcp_client.transactions import get_transaction_detail, list_transactions
from eda_mcp_client.web.formatters import format_eql_view_display, format_reply_markdown, format_tool_display
from eda_mcp_client.web.eql_filters import QueryFilters, build_view_eql, prepare_eql_for_execution
from eda_mcp_client.web.eql_views import match_eql_plans_from_query, match_eql_view_from_query, match_eql_views_from_query, resolve_view, view_keys
from eda_mcp_client.web.cr_catalog import CR_CATALOG, catalog_keys, resolve_cr, routing_guide_rows
from eda_mcp_client.web.query_resolver import Suggestion, format_suggestions_markdown
from eda_mcp_client.web.eda_crd import crd_url_for_cr, fetch_crd_html, format_crd_result, parse_crd_fields
from eda_mcp_client.web.eda_docs import docs_url_for_topic, fetch_eda_docs_markdown, format_docs_result, match_docs_topic
from eda_mcp_client.web.knowledge_router import is_knowledge_query
from eda_mcp_client.web.cr_enrichment import append_enrichment_sections, enrich_cr_detail
from eda_mcp_client.web.service_templates.vnet_template_executor import try_vnet_template_from_args
from eda_mcp_client.web.service_templates.virtualnetwork_template import template_schema
from eda_mcp_client.web.workflow_executor import (
    apply_workflow_confirm,
    build_sync_failure_chat_response,
    find_pending_workflow_from_messages,
    is_workflow_confirm_query,
    is_workflow_undo_query,
    parse_transaction_undo_command,
    try_apply_workflow_confirm,
    try_deterministic_workflow,
    try_undo_workflow_applied,
)
from eda_mcp_client.web.prompt_workflow import (
    discovery_calls_for,
    workflow_appendix_for,
    WORKFLOW_MODE_APPENDIX,
    build_workflow_tool_catalog,
    format_workflow_prompt,
    summarize_discovery_result,
)
from eda_mcp_client.web.prompt_tools import (
    format_workflow_catalog_display,
    normalize_run_query,
    plan_prompt_prefetch,
    plan_vnet_template_prefetch,
)
from eda_mcp_client.web.intent_router import route_query
from eda_mcp_client.web.query_resolver import (
    is_affirmative_web_search_followup,
    is_eda_query,
    is_intentional_workflow_query,
    is_transaction_validation_error,
    plan_web_search_followup,
    resolve_prefetch_calls,
    should_route_general_chat,
    WORKFLOW_WRITE_TOOLS,
)
from eda_mcp_client.web.workflow_definition_executor import try_start_workflow
from eda_mcp_client.web.transaction_args import coerce_dry_run
from eda_mcp_client.web.tool_router import (
    LOCAL_ONLY_TOOLS,
    auto_tool_calls_for_query,
    is_json_tool_stub,
    normalize_tool_call,
    parse_tool_calls_from_content,
)



@dataclass
class ChatConfig:
    api_base: str
    api_key: str
    model: str
    enable_web: bool
    verify_ssl: bool
    max_tool_rounds: int
    agent_mode: str  # prefetch (default) | full

    @property
    def is_full_agent(self) -> bool:
        return self.agent_mode == "full"

    @classmethod
    def load(cls) -> "ChatConfig | None":
        provider = os.getenv("CHAT_PROVIDER", "ollama").lower()
        if provider == "ollama":
            api_key = os.getenv("CHAT_API_KEY", "ollama")
            api_base = os.getenv("CHAT_API_BASE", "http://127.0.0.1:11434/v1")
            model = os.getenv("CHAT_MODEL", "qwen3:8b")
        else:
            api_key = (os.getenv("CHAT_API_KEY") or "").strip()
            if not api_key:
                return None
            api_base = os.getenv("CHAT_API_BASE", "https://api.openai.com/v1")
            model = os.getenv("CHAT_MODEL", "gpt-4o-mini")

        enable_web = os.getenv("CHAT_ENABLE_WEB", "true").lower() in ("1", "true", "yes")
        verify_ssl = os.getenv("CHAT_VERIFY_SSL", "true").lower() in ("1", "true", "yes")
        max_tool_rounds = int(os.getenv("CHAT_MAX_TOOL_ROUNDS", "12"))
        agent_mode = os.getenv("CHAT_AGENT_MODE", "prefetch").lower().strip()
        if agent_mode not in ("prefetch", "full"):
            agent_mode = "prefetch"
        return cls(
            api_base=api_base.rstrip("/"),
            api_key=api_key,
            model=model,
            enable_web=enable_web,
            verify_ssl=verify_ssl,
            max_tool_rounds=max_tool_rounds,
            agent_mode=agent_mode,
        )

SYSTEM_PROMPT_BASE = """You are an autonomous EDA (Event-Driven Automation) agent.

Your job each turn:
1. UNDERSTAND what the user needs.
2. PICK the best MCP tool(s) — use the routing guide and tool list below.
3. CALL tools with correct arguments (exact tool names use hyphens, e.g. list-eda-resources).
4. INTERPRET each tool result: what does it mean? Is the question answered?
5. DECIDE: call another tool if data is missing/wrong/incomplete, OR give the final user-facing answer.

Always write your reasoning in message content before tool calls:
- What you understood
- Which tool you chose and why (over alternatives)
- After results: what you learned and whether another tool is needed

TOOL ROUTING GUIDE (pick the best match):
| User wants | Best tool | Typical arguments |
|------------|-----------|-------------------|
| List any CR type (interfaces, topolinks, fabrics, ISLs, services, routing…) | **list_eda_resources** | resource_type e.g. interface, topolink, fabric, isl, virtualnetwork, defaultrouter |
| One named CR | **get_eda_cr** | resource_type + name |
| All TopoNodes (shortcut) | **list_eda_toponodes** | no args |
| Specific fields (VNI, EVI, AS numbers, oper state…) | **query_eda_view** | combined: `evi and vni`, `evi and vni for bd-1` |
| Allocations | **query_eda_view** | view `allocations` — `.namespace.allocations...`; filter: `allocations for bd-1`, `evi-pool allocations` |
| Custom EQL (paste or advanced) | **run_eda_eql** | e.g. .namespace.resources.cr... fields [status.vni] |
| Transaction list (full log) | list_eda_transactions | limit optional — NOT get-transactions MCP tool |
| One transaction detail | get_eda_transaction_detail | transaction_id |
| Namespaces | list-eda-resources or run-eql | kind namespace / EQL on namespaces |
| Alarms (operational state) | **query_eda_view** | view `alarms_active` — `.namespace.alarms.v1.alarm` |
| MAC address table | **query_eda_view** | view `mac_table` — `.namespace.node.srl.network-instance.bridge-table.mac-table.mac` |
| EVPN routes (types 1–5) | **query_eda_view** | `srl_evpn_rt1_ead` … `srl_evpn_rt5_ip_prefix` — `.namespace.node.srl.network-instance.bgp-rib.evpn.*` |
| Underlay routes | **query_eda_view** | `srl_route_table` — `.namespace.node.srl.route-table` |
| SROS EVPN mac / ip-prefix | **query_eda_view** | `sros_evpn_mac_routes`, `sros_evpn_ip_prefix_routes` |
| Workflow definitions (prompts + templates) | **list_eda_workflow_catalog** | |
| Workflow runs (executed) | list_eda_workflow_runs | |
| Workflow definitions | **start_workflow**, list_eda_workflow_catalog | name + input CR arguments |
| MCP prompts (deploy-fabric, etc.) | **list_eda_prompts**, **run_eda_prompt** | name + arguments |
| Config deviations | list-deviations | |
| SR Linux / SR OS guides (26.7) | **read_nokia_docs** / **search_nokia_docs** | services, routing, QoS, MPLS, VPN |
| EDA docs (how-to, EQL, concepts) | **read_eda_docs** | topics: eql, resources, user-guide — docs.eda.dev/26.4 |
| CRD schema / field definitions | **lookup_eda_crd** | resource_type — crd.eda.dev |
| External docs / errors | web_search, fetch_url | |

If a tool fails or returns empty, try an alternative (e.g. list-eda-resources ↔ run-eql).
Summarize large results for the user; do not dump raw JSON in the final answer.

STATE DATA RULE (critical):
- NEVER suggest CLI commands (show mac address-table, sr_cli, edactl, grep) when EQL/MCP can answer.
- Operational state lives in EQL node tables (`.namespace.node.srl.*`) and alarm tables (`.namespace.alarms.v1.alarm`).
- Use **query_eda_view** or **run_eda_eql** — then present the tool result table. CLI is last resort only.

FINAL ANSWER FORMAT:
- Write in plain English with markdown tables for lists (| col | col |).
- Never respond with a raw JSON object or array as the final answer.
- Use tables for nodes, transactions, alarms, MAC entries, and query results."""



GENERAL_SYSTEM_PROMPT = """You are a helpful assistant in the Nokia EDA chat UI.
Answer general questions directly in plain English (time, greetings, sports, news, programming, etc.).
Use web_search only for current events or external facts you do not know (not for questions about this chat UI or its model); use fetch_url only on URLs returned by web_search.
Never mention knowledge cutoffs, training dates, or "I only know until …" disclaimers.
When web search results are provided in the conversation, answer ONLY from those results.
Never guess documentation URLs (do not invent github.com/Nokia paths).
Do not call EDA MCP tools or trans-post-transaction for general knowledge.
For EDA cluster operations (fabrics, vnets, workflows, resources), tell the user to ask using EDA commands like `show vnets` or `run create-fabric ...`."""

WEB_SEARCH_ANSWER_INSTRUCTION = (
    "Answer from the web search results above only. "
    "Do not mention knowledge cutoffs, training data dates, or model limitations. "
    "Do not call fetch_url or web_search again."
)

EVAL_AFTER_TOOLS = (
    "[Agent step — interpret tool results above. "
    "In your next message: (1) summarize findings, (2) state if the user's question is fully answered, "
    "(3) if not, call the next best tool; if yes, give the final answer without more tool calls.]"
)


def infer_tool_hints(query: str) -> list[str]:
    """Heuristic hints to help the model pick tools (shown in system prompt)."""
    from eda_mcp_client.web.cr_catalog import match_cr_from_query
    from eda_mcp_client.web.query_resolver import _match_qualified_interface, plan_list_query

    q = query.lower()
    hints: list[str] = []
    from eda_mcp_client.web.nokia_docs import is_nokia_docs_query, search_nokia_docs
    if is_nokia_docs_query(query):
        hits = search_nokia_docs(query, limit=2)
        if hits:
            hints.append("→ search_nokia_docs / read_nokia_docs — " + ", ".join(h.get("title", "") for h in hits[:2]))
    if is_knowledge_query(query):
        topic = match_docs_topic(query)
        if topic:
            hints.append(f'→ read_eda_docs(topic="{topic}") — EDA docs at docs.eda.dev/26.4')
        else:
            hints.append("→ read_eda_docs or lookup_eda_crd for schema/docs questions")
    eql_plans = match_eql_plans_from_query(query)
    if eql_plans:
        if len(eql_plans) > 1:
            keys = ", ".join(p.view.key for p in eql_plans)
            hints.append(f"→ query_eda_view for: {keys}")
        else:
            p = eql_plans[0]
            filt = f', filters={p.filters.to_dict()}' if p.filters.to_dict() else ""
            hints.append(f'→ query_eda_view(view="{p.view.key}"{filt}) — {p.view.description}')
    elif q.strip().startswith(".namespace"):
        hints.append("→ run_eda_eql(eql=...) — paste your EQL query")
    plan = plan_list_query(query)
    if plan and plan.suggestions and not plan.tool_calls:
        hints.append("→ Query is ambiguous — try a specific type from the suggestions")
    qual = _match_qualified_interface(q)
    if qual:
        hints.append(f'→ list_eda_resources(resource_type="{qual}")')
    cr = match_cr_from_query(query)
    if cr and not qual:
        hints.append(f'→ list_eda_resources(resource_type="{cr.key}") — list all {cr.label}s in a table')
    elif any(w in q for w in ("node", "toponode", "topo node", "nodes")):
        hints.append("→ list_eda_toponodes or list_eda_resources(resource_type=toponode)")
    if re.search(r"\b(?:transaction|txn|commit)\b", q):
        hints.append("→ list_eda_transactions or get_eda_transaction_detail — not get-transactions")
    if "namespace" in q and not cr:
        hints.append('→ list_eda_resources(resource_type="namespace")')
    from eda_mcp_client.web.eql_path_registry import registry_hints

    reg_hints = registry_hints(query)
    if reg_hints:
        hints.extend(reg_hints)
    elif any(w in q for w in ("alarm", "alarms")) and not cr:
        hints.append('→ query_eda_view(view="alarms_active") — .namespace.alarms.v1.alarm')
    if any(w in q for w in ("workflow", "workflows")):
        hints.append("→ list_eda_workflow_catalog or list workflow definitions / list workflow runs")
    if any(w in q for w in ("prompt", "prompts")):
        hints.append("→ list_eda_prompts or run_eda_prompt(name=...)")
    if "deviation" in q:
        hints.append("→ list-deviations")
    if any(w in q for w in ("eql", "query", "search")) and not cr:
        hints.append("→ eql for flexible filtered queries")
    return hints


def build_system_prompt(mcp_tools: list[dict[str, Any]], user_query: str = "") -> str:
    lines = []
    for t in mcp_tools:
        desc = (t.get("description") or t.get("title") or "").replace("\n", " ")[:160]
        lines.append(f"- {t['name']}: {desc}")
    tool_section = "\n".join(lines) if lines else "(no MCP tools loaded)"
    hints = infer_tool_hints(user_query)
    hint_section = ""
    if hints:
        hint_section = "\n\nSuggested tools for this question:\n" + "\n".join(hints)
    return SYSTEM_PROMPT_BASE + f"\n\nMCP tools ({len(mcp_tools)}):\n" + tool_section + hint_section



def _first_display_from_tool_result(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """Pick formatted_tables[0] or build text display from reply (diagnostic workflows have no txn table)."""
    if not isinstance(result, dict):
        return None
    tables = result.get("formatted_tables")
    if isinstance(tables, list) and tables:
        first = tables[0]
        if isinstance(first, dict):
            return first
    reply = str(result.get("reply") or "").strip()
    if reply:
        summary = reply.split(chr(10))[0].replace("*", "").strip()[:120]
        return {"type": "text", "title": "Workflow", "summary": summary, "markdown": reply}
    return None

def compress_tool_result(name: str, result: Any) -> Any:
    """Shrink large tool output so the model can interpret and decide next steps."""
    if isinstance(result, dict) and result.get("isError"):
        return result

    data = result
    if isinstance(result, dict) and "structuredContent" in result:
        data = result.get("structuredContent") or result

    if isinstance(data, dict) and isinstance(data.get("data"), list):
        rows = data["data"]
        if len(rows) > 8:
            preview = []
            for row in rows[:8]:
                if not isinstance(row, dict):
                    preview.append(row)
                    continue
                preview.append({
                    "name": row.get("name") or row.get("metadata", {}).get("name"),
                    "namespace": row.get(".namespace.name") or row.get("metadata", {}).get("namespace"),
                    "kind": row.get("kind"),
                    "state": (row.get("status") or {}).get("node-state") if isinstance(row.get("status"), dict) else row.get("state"),
                    "role": (row.get("metadata") or {}).get("labels", {}).get("eda.nokia.com/role"),
                })
            return {
                "_agent_summary": True,
                "tool": name,
                "total_count": len(rows),
                "preview": preview,
                "note": f"Showing 8 of {len(rows)} rows. Use get-eda-resource or run-eql for one item if needed.",
            }

    if isinstance(result, dict) and "transactions" in result:
        return result

    if isinstance(result, dict):
        raw = json.dumps(result, default=str)
        if len(raw) > 12000:
            return {"_agent_summary": True, "tool": name, "truncated_json": raw[:12000], "note": "truncated"}
    return result




def _view_keys_schema() -> dict[str, Any]:
    return {
        "type": "string",
        "description": "Predefined EQL field view key",
        "enum": view_keys(),
    }


def _resource_type_schema() -> dict[str, Any]:
    return {
        "type": "string",
        "description": "CR type key from the EDA catalog",
        "enum": catalog_keys(),
    }

LOCAL_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_eda_docs",
            "description": (
                "Fetch Nokia EDA public documentation from docs.eda.dev/26.4. "
                "Use for how-to, EQL syntax, resources/KRM concepts, API overview. "
                "Topics: any catalog resource_type (e.g. fabric, interface, virtualnetwork), eql, resources, user-guide, api, or a docs path."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "Docs topic key or path, e.g. eql, resources, user-guide, bridgedomain",
                    },
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_nokia_docs",
            "description": "Fetch Nokia SR Linux or SR OS 26.7 guide chapter (services, routing, QoS, MPLS, VPN).",
            "parameters": {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]},
        },
    },
    {"type": "function", "function": {
            "name": "search_nokia_docs",
            "description": "Search Nokia SR Linux/SR OS 26.7 ingested guide catalog.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "platform": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]},
        },
    },
    {"type": "function", "function": {
            "name": "lookup_eda_crd",
            "description": (
                "Look up EDA Custom Resource Definition fields (SPEC/STATUS) from crd.eda.dev. "
                "Use when the user asks what fields a CR has, CRD schema, or what is bridgedomain/router."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "resource_type": _resource_type_schema(),
                },
                "required": ["resource_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_toponodes",
            "description": (
                "List ALL EDA TopoNodes. Use for: show/list all nodes, toponodes, network elements, "
                "nodes in a table. No arguments required — always prefer this over list-eda-resources."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_resources",
            "description": (
                "List ALL EDA custom resources of a given type as a table. "
                "Use for: interfaces, topolinks, fabrics, ISLs (interswitch links), "
                "routers, virtual networks (overlay), bridge domains, VLANs, "
                "default routers/interfaces, BGP groups/peers, OSPF areas/instances/interfaces, breakouts, routing policies, namespaces, alarms, toponodes. "
                "Prefer this over raw list-eda-resources."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "resource_type": _resource_type_schema(),
                },
                "required": ["resource_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_eda_cr",
            "description": "Get one named EDA custom resource by type and name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "resource_type": _resource_type_schema(),
                    "name": {"type": "string", "description": "Resource name"},
                },
                "required": ["resource_type", "name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_transactions",
            "description": (
                "List EDA transactions from the full REST transaction log "
                "(thousands of rows). Prefer this over the get-transactions MCP tool."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Max rows to return (default 25, max 100)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_eda_view",
            "description": (
                "Run a predefined EQL field query and return a focused table. "
                "Views: bridgedomain_vni (L2 VNI), router_vni (L3 router VNI), bgp_peer_as (Peer AS + Local AS), "
                "bgp_peer_peer_as_only, interface_oper_state, topolink_state. "
                "Use when the user asks for specific fields like VNI, AS numbers, oper state — not full CR dumps."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        **_view_keys_schema(),
                    },
                },
                "required": ["view"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_eda_eql",
            "description": (
                "Run a raw EQL query against the EDA cluster. Use for field projections: "
                "fields [status.vni], fields [spec.peerAS], filters with where (...). "
                "Prefer query_eda_view for known patterns (VNI, AS numbers)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "eql": {"type": "string", "description": "Full EQL query string"},
                },
                "required": ["eql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_workflow_runs",
            "description": (
                "List executed EDA workflow runs in the cluster (runtime instances). "
                "Use for: workflow runs, executed workflows, running/completed/failed workflows. "
                "NOT for workflow definitions/templates — use list_eda_resources(resource_type=workflowdefinition)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Max rows to return (default 50, max 200)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_eda_transaction_detail",
            "description": "Get full execution detail for one EDA transaction by numeric ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "transaction_id": {"type": "integer", "description": "Transaction ID, e.g. 4035"},
                },
                "required": ["transaction_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_workflow_catalog",
            "description": (
                "List runnable EDA workflows: MCP prompts (create-fabric, deploy-fabric, etc.) "
                "plus WorkflowDefinition CR templates in the cluster. "
                "Use when the user asks to list workflows without specifying runs vs definitions."
            ),
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_prompts",
            "description": (
                "List MCP prompt templates available on the server "
                "(e.g. deploy-fabric, create-fabric, rotate-node-certificate)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_vnet_template_schema",
            "description": "Return the VirtualNetwork (vnet) service template field schema and validation rules.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_vnet_template",
            "description": (
                "Create a VirtualNetwork service from a vnet template profile. "
                "Mandatory: name, namespace. Use profile: l2-only | l2-irb | l3-routed-only. "
                "Dry-runs via trans-post-transaction."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "namespace": {"type": "string"},
                    "profile": {
                        "type": "string",
                        "enum": ["l2-only", "l2-irb", "l3-routed-only"],
                        "description": "Template profile",
                    },
                    "router_id": {"type": "string"},
                    "ipv4_prefix": {"type": "string"},
                    "ipv6_prefix": {"type": "string"},
                    "vlan_id": {"type": "string"},
                    "interface_selectors": {"type": "string"},
                    "interface": {"type": "string", "description": "Fabric interface ref (l3-routed-only)"},
                    "routed_vlan_id": {"type": "string"},
                    "bridge_domain_enabled": {"type": "boolean"},
                    "router_enabled": {"type": "boolean"},
                    "irb_enabled": {"type": "boolean"},
                    "vlan_enabled": {"type": "boolean"},
                    "routed_enabled": {"type": "boolean"},
                },
                "required": ["name", "namespace"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_workflow",
            "description": (
                "Start an EDA WorkflowDefinition: creates the workflow input CR "
                "(flowDefinitionResource kind) via trans-post-transaction. "
                "Dry-runs by default; set dry_run=false to apply immediately. "
                "Example: start workflow oam-ping-gvk with arguments name=ping1 namespace=eda"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "WorkflowDefinition metadata.name or kind alias"},
                    "arguments": {
                        "type": "object",
                        "description": "Input CR fields (name, namespace, spec key=value)",
                        "additionalProperties": True,
                    },
                    "dry_run": {
                        "type": "boolean",
                        "description": "If true (default), dry-run only; user confirms to apply",
                        "default": True,
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_eda_workflow_definition",
            "description": (
                "Execute an EDA WorkflowDefinition by name. Creates the workflow input CR "
                "(flowDefinitionResource kind) via trans-post-transaction dry-run first. "
                "Example: run workflow fabrics-islping name=my-ping namespace=eda"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "WorkflowDefinition metadata.name"},
                    "arguments": {
                        "type": "object",
                        "description": "Input CR fields (name, namespace, plus spec key=value)",
                        "additionalProperties": True,
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_eda_prompt",
            "description": (
                "Execute an MCP workflow prompt by name. Fetches the workflow template then runs the "
                "agent to discover resources, dry-run, and apply changes. "
                "Use for deploy-fabric, create-fabric, rotate-node-certificate."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Prompt name, e.g. deploy-fabric",
                    },
                    "arguments": {
                        "type": "object",
                        "description": "Prompt arguments",
                        "properties": {
                            "fabric_name": {"type": "string"},
                            "fabric_namespace": {"type": "string"},
                            "underlay_protocol": {"type": "string"},
                            "overlay_protocol": {"type": "string"},
                            "node_name": {"type": "string"},
                            "namespace": {"type": "string"},
                        },
                    },
                },
                "required": ["name"],
            },
        },
    },

    {
        "type": "function",
        "function": {
            "name": "list_alarm_workflow_mappings",
            "description": (
                "List configured alarm-to-workflow mapping rules. "
                "Shows regex patterns, target diagnostic workflow, and severity filters."
            ),
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trigger_workflow_for_alarm",
            "description": (
                "Match an active alarm to a diagnostic workflow and start it. "
                "Provide alarm_id or alarm payload. Optionally override workflow name."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "alarm_id": {"type": "string", "description": "Alarm name/id from alarms_active view"},
                    "alarm": {"type": "object", "description": "Alarm payload (name, severity, resource, namespace)"},
                    "workflow": {"type": "string", "description": "Override mapped workflow (ping, routetrace, ...)"},
                    "dry_run": {"type": "boolean", "default": True},
                    "cooldown_seconds": {"type": "integer", "description": "Skip if same alarm+workflow triggered within N seconds"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_diagnostic_workflow",
            "description": (
                "Start a diagnostic WorkflowDefinition by key: ping, routetrace, checkinterfaces, "
                "checkdefaultbgppeers, techsupport, islping, edgeping, systemping, routelookup, attachmentlookup."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow": {"type": "string", "description": "Diagnostic workflow key or kind alias"},
                    "arguments": {"type": "object", "additionalProperties": True, "description": "node, namespace, fabric, prefix, ..."},
                    "dry_run": {"type": "boolean", "default": True},
                },
                "required": ["workflow"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_eda_workflow_wizard",
            "description": "List EDA MCP prompts and diagnostic WorkflowDefinitions from cluster",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_diagnostic_workflows",
            "description": (
                "Catalog of supported diagnostic workflows with required inputs and resolved WorkflowDefinition names."
            ),
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },

]

WEB_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the public web for documentation, errors, or information outside EDA.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search query"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch readable text from a public HTTP/HTTPS URL.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "URL to fetch"}},
                "required": ["url"],
            },
        },
    },
]


def mcp_tools_to_openai(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    skip = LOCAL_ONLY_TOOLS | {"list-eda-resources", "list-workflows", "eql"}
    for tool in tools:
        name = tool["name"]
        if name in skip:
            continue
        schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
        desc = (tool.get("description") or tool.get("title") or name)[:2000]
        out.append({
            "type": "function",
            "function": {"name": name, "description": desc, "parameters": schema},
        })
    return out


LLM_EXCLUDED_TOOLS = WORKFLOW_WRITE_TOOLS | frozenset({
    "run_eda_prompt",
    "start_workflow",
    "run_eda_workflow_definition",
    "create_vnet_template",
})


def _local_tools_for_llm() -> list[dict[str, Any]]:
    return [t for t in LOCAL_TOOLS if (t.get("function") or {}).get("name") not in LLM_EXCLUDED_TOOLS]


def mcp_tools_to_openai_readonly(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """MCP tools exposed to the general EDA chat agent (read/query only)."""
    out: list[dict[str, Any]] = []
    skip = LOCAL_ONLY_TOOLS | {"list-eda-resources", "list-workflows", "eql"} | LLM_EXCLUDED_TOOLS
    for tool in tools:
        name = tool["name"]
        if name in skip:
            continue
        schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
        desc = (tool.get("description") or tool.get("title") or name)[:2000]
        out.append({
            "type": "function",
            "function": {"name": name, "description": desc, "parameters": schema},
        })
    return out


def build_llm_tool_catalog(mcp_tools: list[dict[str, Any]], *, enable_web: bool) -> list[dict[str, Any]]:
    """Tools for the EDA chat agent loop — excludes workflow writes and trans-post-transaction."""
    catalog = _local_tools_for_llm() + mcp_tools_to_openai_readonly(mcp_tools)
    if enable_web:
        catalog.extend(WEB_TOOLS)
    return catalog


def build_tool_catalog(mcp_tools: list[dict[str, Any]], *, enable_web: bool) -> list[dict[str, Any]]:
    catalog = list(LOCAL_TOOLS) + mcp_tools_to_openai(mcp_tools)
    if enable_web:
        catalog.extend(WEB_TOOLS)
    return catalog

def mcp_tool_dicts_from_session_tools(tools_raw: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "title": t.title,
            "description": t.description,
            "inputSchema": t.inputSchema,
        }
        for t in tools_raw
    ]


async def load_mcp_tool_dicts(client: EdaMcpClient) -> list[dict[str, Any]]:
    from eda_mcp_client.web.session import list_mcp_tools

    tools_raw = await list_mcp_tools(client)
    return mcp_tool_dicts_from_session_tools(tools_raw)


async def resolve_mcp_tools_for_chat(
    mcp_tools: list[dict[str, Any]],
    with_mcp: Any,
) -> list[dict[str, Any]]:
    """Load MCP tool metadata only when the agent/workflow loop needs it (skip for prefetch-only)."""
    if mcp_tools:
        return mcp_tools
    loaded: list[dict[str, Any]] = []

    async def _load(client: EdaMcpClient | None):
        if client is None:
            raise RuntimeError("MCP client required to load tools")
        loaded.extend(await load_mcp_tool_dicts(client))

    await with_mcp(_load)
    return loaded



def _web_http_timeout() -> httpx.Timeout:
    read_s = float(os.getenv("CHAT_WEB_TIMEOUT", "8"))
    return httpx.Timeout(connect=3.0, read=read_s, write=5.0, pool=5.0)


def _web_html_fallback_enabled() -> bool:
    return os.getenv("CHAT_WEB_HTML_FALLBACK", "true").lower() in ("1", "true", "yes")


async def web_search(query: str, *, verify_ssl: bool = True) -> str:
    headers = {"User-Agent": "eda-mcp-client/0.1"}
    timeout = _web_http_timeout()
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, verify=verify_ssl) as client:
        r = await client.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_redirect": 1, "no_html": 1},
            headers=headers,
        )
        r.raise_for_status()
        data = r.json()
        parts: list[str] = []
        if data.get("AbstractText"):
            parts.append(data["AbstractText"])
            if data.get("AbstractURL"):
                parts.append(f"Source: {data['AbstractURL']}")
        for topic in data.get("RelatedTopics", [])[:6]:
            if isinstance(topic, dict) and topic.get("Text"):
                parts.append(topic["Text"])
            elif isinstance(topic, dict):
                for sub in topic.get("Topics", [])[:2]:
                    if sub.get("Text"):
                        parts.append(sub["Text"])
        if parts:
            return "\n".join(parts)
        if not _web_html_fallback_enabled():
            return "No web results found."
        try:
            html_r = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                headers=headers,
            )
            html_r.raise_for_status()
        except httpx.TimeoutException:
            return "No web results found (search timed out)."
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</', html_r.text, flags=re.S)
        cleaned = [re.sub(r"<[^>]+>", "", s).strip() for s in snippets[:4]]
        cleaned = [c for c in cleaned if c]
        return "\n".join(cleaned) if cleaned else "No web results found."


def _strip_html(html: str) -> str:
    html = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


async def fetch_url(url: str, *, verify_ssl: bool = True) -> str:
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")
    fetch_timeout = httpx.Timeout(
        connect=3.0,
        read=float(os.getenv("CHAT_FETCH_TIMEOUT", "10")),
        write=5.0,
        pool=5.0,
    )
    async with httpx.AsyncClient(timeout=fetch_timeout, follow_redirects=True, verify=verify_ssl) as client:
        r = await client.get(url, headers={"User-Agent": "eda-mcp-client/0.1"})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "json" in ctype:
            try:
                return json.dumps(r.json(), indent=2)[:12000]
            except json.JSONDecodeError:
                pass
        text = _strip_html(r.text) if "html" in ctype or "<html" in r.text[:500].lower() else r.text
        return text[:12000] or "(empty response)"


def _tool_result_payload(result) -> dict[str, Any]:
    from eda_mcp_client.web.tool_results import tool_result_payload

    return tool_result_payload(result)


def _is_external_tool(name: str) -> bool:
    return name in {"web_search", "fetch_url"}


async def execute_tool(
    client: EdaMcpClient | None,
    name: str,
    arguments: dict[str, Any],
    *,
    verify_ssl: bool = True,
) -> Any:
    name, arguments = normalize_tool_call(name, arguments)


    if name == "list_eda_resources":
        if client is None:
            raise RuntimeError("MCP client required for list_eda_resources")
        cr = resolve_cr(str(arguments.get("resource_type") or ""))
        if not cr:
            raise ValueError(f"Unknown resource_type: {arguments.get('resource_type')!r}. Use one of: {catalog_keys()}")
        result = await client.call_tool("list-eda-resources", cr.list_args("all"))
        payload = _tool_result_payload(result)
        payload["resource_type"] = cr.key
        payload["kind"] = cr.kind
        show_all = str(arguments.get("show_all") or "").lower() in {"1", "true", "yes"}
        max_display = int(arguments.get("max_display") or 0)
        if show_all:
            max_display = 500
        elif max_display:
            max_display = min(max(max_display, 1), 500)
        else:
            max_display = 50
        payload["max_display"] = max_display
        list_filters: dict[str, str] = {}
        if arguments.get("node"):
            list_filters["node"] = str(arguments["node"])
        if arguments.get("name"):
            list_filters["name"] = str(arguments["name"])
        if arguments.get("fabric"):
            list_filters["fabric"] = str(arguments["fabric"])
        if arguments.get("namespace"):
            list_filters["namespace"] = str(arguments["namespace"])
        if arguments.get("oper_state"):
            list_filters["oper_state"] = str(arguments["oper_state"])
        if list_filters:
            from eda_mcp_client.web.resource_list import filter_cr_rows, list_filter_label
            from eda_mcp_client.web.tool_results import rows_from_tool_result

            rows = filter_cr_rows(rows_from_tool_result(payload), list_filters)
            sc = payload.get("structuredContent")
            if isinstance(sc, dict):
                sc["data"] = rows
            payload["list_filters"] = list_filters
            payload["filter_label"] = list_filter_label(list_filters)
        return payload

    if name == "get_eda_cr":
        if client is None:
            raise RuntimeError("MCP client required for get_eda_cr")
        cr = resolve_cr(str(arguments.get("resource_type") or ""))
        if not cr:
            raise ValueError(f"Unknown resource_type: {arguments.get('resource_type')!r}")
        res_name = str(arguments.get("name") or "")
        if not res_name:
            raise ValueError("name is required for get_eda_cr")
        ns = str(
            arguments.get("namespace")
            or arguments.get("fabric_namespace")
            or ""
        ).strip() or None
        result = await client.call_tool("get-eda-resource", cr.list_args(res_name, namespace=ns))
        payload = _tool_result_payload(result)
        payload["resource_type"] = cr.key
        payload["kind"] = cr.kind
        payload["name"] = res_name
        from eda_mcp_client.web.formatters import _extract_single_cr
        from eda_mcp_client.web.cr_report import render_cr_report

        cr_obj = _extract_single_cr(payload)
        if cr_obj:

            async def _mcp_call(tool: str, args: dict[str, Any]) -> Any:
                r = await client.call_tool(tool, args)
                return _tool_result_payload(r)

            sections = await enrich_cr_detail(cr_obj, cr.kind, res_name, _mcp_call)
            if sections:
                md, _ = render_cr_report(cr_obj, kind=cr.kind, name=res_name)
                payload["_enriched_markdown"] = append_enrichment_sections(md, sections)
        return payload

    if name == "list_eda_toponodes":
        return await execute_tool(
            client,
            "list_eda_resources",
            {"resource_type": "toponode", "max_display": int(arguments.get("max_display") or 50)},
            verify_ssl=verify_ssl,
        )



    if name == "query_eda_view":
        if client is None:
            raise RuntimeError("MCP client required for query_eda_view")
        view_key = str(arguments.get("view") or "")
        if view_key == "services_overview":
            from eda_mcp_client.web.services_overview import (
                ServicesOverviewFilters,
                fetch_services_overview,
            )

            async def _mcp_call(tool: str, args: dict[str, Any]) -> Any:
                r = await client.call_tool(tool, args)
                return _tool_result_payload(r)

            filters = ServicesOverviewFilters.from_dict(arguments.get("filters"))
            return await fetch_services_overview(_mcp_call, filters)
        if view_key == "fabrics_overview":
            from eda_mcp_client.web.fabrics_overview import (
                FabricsOverviewFilters,
                fetch_fabrics_overview,
            )

            async def _mcp_call_fab(tool: str, args: dict[str, Any]) -> Any:
                r = await client.call_tool(tool, args)
                return _tool_result_payload(r)

            fab_filters = FabricsOverviewFilters.from_dict(arguments.get("filters"))
            return await fetch_fabrics_overview(_mcp_call_fab, fab_filters)

        if view_key == "interconnects_overview":
            from eda_mcp_client.web.interconnects_overview import (
                InterconnectsOverviewFilters,
                fetch_interconnects_overview,
            )

            async def _mcp_call_ic(tool: str, args: dict[str, Any]) -> Any:
                r = await client.call_tool(tool, args)
                return _tool_result_payload(r)

            ic_filters = InterconnectsOverviewFilters.from_dict(arguments.get("filters"))
            return await fetch_interconnects_overview(_mcp_call_ic, ic_filters)


        view = resolve_view(view_key)
        if not view:
            raise ValueError(f"Unknown view: {arguments.get('view')!r}. Use one of: {view_keys()}")
        filters = QueryFilters.from_dict(arguments.get("filters"))
        eql = prepare_eql_for_execution(build_view_eql(view, filters))
        result = await client.call_tool("eql", {"eql": eql})
        payload = _tool_result_payload(result)
        payload["view"] = view.key
        payload["columns"] = view.column_spec()
        payload["eql"] = eql
        payload["filters"] = filters.to_dict()
        data = (payload.get("structuredContent") or {}).get("data") or []
        fallbacks = list(arguments.get("_fallback_views") or [])
        if not data and fallbacks:
            for fb_key in fallbacks:
                fb_view = resolve_view(str(fb_key))
                if not fb_view:
                    continue
                fb_eql = prepare_eql_for_execution(build_view_eql(fb_view, filters))
                fb_result = await client.call_tool("eql", {"eql": fb_eql})
                fb_payload = _tool_result_payload(fb_result)
                fb_data = (fb_payload.get("structuredContent") or {}).get("data") or []
                if fb_data:
                    fb_payload["view"] = fb_view.key
                    fb_payload["columns"] = fb_view.column_spec()
                    fb_payload["eql"] = fb_eql
                    fb_payload["filters"] = filters.to_dict()
                    fb_payload["_fallback_view"] = fb_key
                    fb_payload["_primary_view"] = view.key
                    return fb_payload
        return payload

    if name == "run_eda_eql":
        if client is None:
            raise RuntimeError("MCP client required for run_eda_eql")
        eql = prepare_eql_for_execution(
            str(arguments.get("eql") or "").strip(),
            preserve_fields=bool(arguments.get("preserve_fields")),
        )
        if not eql:
            raise ValueError("eql is required")
        result = await client.call_tool("eql", {"eql": eql})
        payload = _tool_result_payload(result)
        payload["eql"] = eql
        matched = match_eql_view_from_query(eql)
        if matched:
            payload["view"] = matched.key
            payload["columns"] = matched.column_spec()
        return payload

    if name == "list_eda_workflow_runs":
        if client is None:
            raise RuntimeError("MCP client required for list_eda_workflow_runs")
        result = await client.call_tool("list-workflows", {})
        payload = _tool_result_payload(result)
        data = (payload.get("structuredContent") or {}).get("data", [])
        if not isinstance(data, list):
            data = []
        limit = min(max(int(arguments.get("limit") or 50), 1), 200)
        total = len(data)
        if total > limit:
            payload["structuredContent"] = {"data": data[:limit], "total_count": total}
            payload["note"] = f"Showing {limit} of {total} workflow run(s)."
        payload["count"] = total
        return payload


    if name == "list_eda_workflow_catalog":
        if not client:
            raise RuntimeError("MCP client required for list_eda_workflow_catalog")
        prompts_result = await client.list_prompts()
        prompts = [
            {
                "name": p.name,
                "description": p.description or "",
                "arguments": [
                    {"name": a.name, "required": a.required, "description": a.description or ""}
                    for a in (p.arguments or [])
                ],
            }
            for p in prompts_result
        ]
        defs_result = await execute_tool(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        payload = {"prompts": prompts, "definitions": definitions}
        display = format_workflow_catalog_display(payload)
        return {"structuredContent": payload, "display": display}

    if name == "list_eda_prompts":
        if client is None:
            raise RuntimeError("MCP client required for list_eda_prompts")
        prompts = await client.list_prompts()
        return {
            "prompts": [
                {
                    "name": p.name,
                    "description": p.description,
                    "arguments": [
                        {
                            "name": a.name,
                            "required": a.required,
                            "description": a.description,
                        }
                        for a in (p.arguments or [])
                    ],
                }
                for p in prompts
            ],
        }



    if name == "get_vnet_template_schema":
        from eda_mcp_client.web.field_policy import annotate_schema, get_request_groups

        schema = annotate_schema("virtualnetwork", template_schema(), get_request_groups())
        return {
            "structuredContent": schema,
            "display": {
                "type": "text",
                "title": "VirtualNetwork template",
                "summary": schema.get("template", "virtualnetwork/v1"),
                "markdown": "### Fields\nSee structuredContent for sections, rules, and exposed spec fields.",
                "report": True,
            },
        }

    if name == "create_vnet_template":
        if client is None:
            raise RuntimeError("MCP client required for create_vnet_template")

        from eda_mcp_client.web.field_policy import enforce_writable_args, get_request_groups

        arguments = enforce_writable_args(
            "virtualnetwork",
            dict(arguments or {}),
            get_request_groups(),
        )

        async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        result = await try_vnet_template_from_args(_exec, client, arguments)
        return {"structuredContent": result, "display": _first_display_from_tool_result(result)}

    if name in ("start_workflow", "run_eda_workflow_definition"):
        if client is None:
            raise RuntimeError("MCP client required for start_workflow")
        return await _run_workflow_definition_tool(client, arguments, verify_ssl=verify_ssl)

    if name == "run_eda_prompt":
        if client is None:
            raise RuntimeError("MCP client required for run_eda_prompt")
        pname = str(arguments.get("name") or "").strip()
        if not pname:
            raise ValueError("name is required for run_eda_prompt")
        pargs = arguments.get("arguments") or {}
        if not isinstance(pargs, dict):
            pargs = {}
        pargs = {str(k): str(v) for k, v in pargs.items() if v is not None and str(v).strip()}
        result = await client.get_prompt(pname, pargs)
        messages = []
        for message in result.messages:
            content = message.content
            if hasattr(content, "text"):
                messages.append({"role": message.role, "text": content.text})
            else:
                messages.append({"role": message.role, "text": str(content)})
        return {
            "name": pname,
            "description": result.description,
            "arguments": pargs,
            "messages": messages,
        }

    if name == "list_eda_transactions":
        limit = min(max(int(arguments.get("limit") or 25), 1), 100)
        rows, source = await list_transactions(client)
        return {
            "source": source,
            "count": len(rows),
            "showing": min(limit, len(rows)),
            "transactions": rows[:limit],
            "note": f"Showing first {min(limit, len(rows))} of {len(rows)} transactions.",
        }
    if name == "get_eda_transaction_detail":
        tid = int(arguments["transaction_id"])
        return await get_transaction_detail(client, tid)
    if name == "read_eda_docs":
        topic = str(arguments.get("topic") or "user-guide").strip()
        url = docs_url_for_topic(topic)
        text = await fetch_eda_docs_markdown(url, verify_ssl=verify_ssl)
        payload = format_docs_result(topic, url, text)
        payload["text"] = text[:12000]
        return payload

    if name == "read_nokia_docs":
        from eda_mcp_client.web.nokia_docs import read_nokia_docs
        topic = str(arguments.get("topic") or "").strip()
        payload = await read_nokia_docs(topic, verify_ssl=verify_ssl)
        payload["text"] = (payload.get("markdown") or "")[:12000]
        return payload
    if name == "search_nokia_docs":
        from eda_mcp_client.web.nokia_docs import search_nokia_docs
        q = str(arguments.get("query") or "").strip()
        hits = search_nokia_docs(q, limit=int(arguments.get("limit") or 6), platform=arguments.get("platform"))
        return {"query": q, "count": len(hits), "results": hits}

    if name == "list_alarm_workflow_mappings":
        from eda_mcp_client.alarm_monitor.tools import tool_list_alarm_workflow_mappings

        payload = await tool_list_alarm_workflow_mappings()
        return {"structuredContent": payload, "display": payload.get("display")}

    if name == "list_eda_workflow_wizard":
        from eda_mcp_client.web.workflow_wizard import build_prompt_catalog, format_prompt_catalog_display

        async def _exec_wiz(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        prompts = await client.list_prompts()
        defs_result = await _exec_wiz(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        payload = build_prompt_catalog(prompts, definitions)
        display = format_prompt_catalog_display(payload)
        return {"structuredContent": payload, "display": display}

    if name == "list_diagnostic_workflows":
        from eda_mcp_client.alarm_monitor.tools import tool_list_diagnostic_workflows

        async def _exec_list(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        payload = await tool_list_diagnostic_workflows(_exec_list, client)
        return {"structuredContent": payload, "display": payload.get("display")}

    if name == "run_diagnostic_workflow":
        from eda_mcp_client.alarm_monitor.tools import tool_run_diagnostic_workflow

        async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        wf = str(arguments.get("workflow") or "").strip()
        if not wf:
            raise ValueError("workflow is required for run_diagnostic_workflow")
        dry_run = arguments.get("dry_run", False)
        if isinstance(dry_run, str):
            dry_run = dry_run.lower() not in ("false", "0", "no")
        payload = await tool_run_diagnostic_workflow(
            _exec,
            client,
            workflow=wf,
            arguments=arguments.get("arguments") or {},
            dry_run=bool(dry_run),
        )
        if payload.get("ok") and not dry_run:
            from eda_mcp_client.web.workflow_results import poll_workflow_execution_results

            outcome = payload.get("outcome") if isinstance(payload.get("outcome"), dict) else {}
            outcome.setdefault("workflow_key", wf)
            polled = await poll_workflow_execution_results(_exec, client, outcome=outcome)
            payload["formatted_tables"] = list(polled.get("displays") or [])
            note = str(polled.get("summary_note") or "").strip()
            if note:
                payload["execution_note"] = note
        outcome = payload.get("outcome") if isinstance(payload.get("outcome"), dict) else {}
        wf_cr = outcome.get("workflow_cr") if isinstance(outcome.get("workflow_cr"), dict) else {}
        wf_meta = wf_cr.get("metadata") if isinstance(wf_cr.get("metadata"), dict) else {}
        wf_spec = wf_cr.get("spec") if isinstance(wf_cr.get("spec"), dict) else {}
        if wf_meta.get("name"):
            payload["workflow_run_context"] = {
                "workflow_name": str(wf_meta.get("name") or "").strip(),
                "workflow_key": str(payload.get("workflow") or outcome.get("workflow_key") or wf_spec.get("type") or "").strip(),
                "workflow_definition": str(payload.get("workflow_definition") or wf_spec.get("type") or "").strip(),
                "namespace": str(wf_meta.get("namespace") or "").strip() or None,
            }
        from eda_mcp_client.web.workflow_prompt_catalog import format_diagnostic_workflow_run_display
        display = format_diagnostic_workflow_run_display(payload)
        return {"structuredContent": payload, "display": display}

    if name == "trigger_workflow_for_alarm":
        from eda_mcp_client.alarm_monitor.tools import tool_trigger_workflow_for_alarm

        async def _exec_alarm(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        dry_run = arguments.get("dry_run", True)
        if isinstance(dry_run, str):
            dry_run = dry_run.lower() not in ("false", "0", "no")
        cooldown = int(arguments.get("cooldown_seconds") or 0)
        payload = await tool_trigger_workflow_for_alarm(
            _exec_alarm,
            client,
            alarm_id=arguments.get("alarm_id"),
            alarm=arguments.get("alarm") if isinstance(arguments.get("alarm"), dict) else None,
            workflow=arguments.get("workflow"),
            dry_run=bool(dry_run),
            cooldown_seconds=cooldown,
        )
        return {"structuredContent": payload}

    if name == "lookup_eda_crd":
        cr = resolve_cr(str(arguments.get("resource_type") or ""))
        if not cr:
            raise ValueError(f"Unknown resource_type: {arguments.get('resource_type')!r}")
        url = crd_url_for_cr(cr)
        raw = await fetch_crd_html(url, verify_ssl=verify_ssl)
        fields = parse_crd_fields(raw)
        note = ""
        if cr.kind.lower() in ("bridgedomainstate", "routerstate"):
            note = "Note: state CR — showing parent config CRD; operational state fields may also appear under STATUS."
        payload = format_crd_result(cr, url, fields, note=note)
        payload["text"] = raw[:8000]
        return payload

    if name == "web_search":
        return {"results": await web_search(str(arguments["query"]), verify_ssl=verify_ssl)}
    if name == "fetch_url":
        url = arguments.get("url")
        if not url:
            raise ValueError('fetch_url requires a "url" argument (http:// or https://)')
        return {"text": await fetch_url(str(url), verify_ssl=verify_ssl)}

    if name == "trans-post-transaction":
        if client is None:
            raise RuntimeError("MCP client required for trans-post-transaction")
        from eda_mcp_client.web.transaction_gateway import post_transaction
        try:
            return await post_transaction(client, arguments)
        except ValueError as exc:
            if is_transaction_validation_error(exc):
                raise ValueError(str(exc)) from exc
            raise

    if name in ("get-diagnostic-results", "get-diagnostic-results-by-name"):
        if client is None:
            raise RuntimeError(f"MCP client required for {name}")
        result = await client.call_tool(name, arguments)
        return _tool_result_payload(result)

    if client is None:
        raise RuntimeError(f"MCP client required for tool {name}")
    result = await client.call_tool(name, arguments)
    return _tool_result_payload(result)


def format_error(exc: BaseException) -> str:
    """Flatten ExceptionGroup / TaskGroup errors into a readable message."""
    if isinstance(exc, BaseExceptionGroup):
        parts = [format_error(sub) for sub in exc.exceptions]
        return "; ".join(p for p in parts if p)
    from eda_mcp_client.web.auth_errors import is_keycloak_token_error, session_expired_detail

    if is_keycloak_token_error(exc):
        return session_expired_detail(exc)
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
        url = str(exc.request.url)
        if "keycloak" in url or "openid-connect/token" in url:
            return session_expired_detail(exc)
    if isinstance(exc, ValueError) and "EDA" in str(exc):
        return str(exc)
    cause = exc.__cause__ or exc.__context__
    if cause and str(cause) not in str(exc):
        return f"{exc} — {format_error(cause)}"
    return str(exc)

def _mcp_error_text(result: dict[str, Any]) -> str:
    """Extract readable error text from an MCP tool result payload."""
    content = result.get("content") or []
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            txt = block.get("text")
            if txt:
                parts.append(str(txt))
    if parts:
        return "\n".join(parts)[:8000]
    sc = result.get("structuredContent")
    if sc is not None:
        return json.dumps(sc, default=str)[:8000]
    return "MCP tool returned an error"



def _llm_headers(config: ChatConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if config.api_key and config.api_key not in {"ollama", "local", "none"}:
        headers["Authorization"] = f"Bearer {config.api_key}"
    return headers


async def chat_completion(
    config: ChatConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    tool_choice: str = "auto",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "tools": tools,
        "tool_choice": tool_choice,
    }
    if os.getenv("CHAT_PROVIDER", "ollama").lower() == "ollama":
        payload["keep_alive"] = os.getenv("CHAT_KEEP_ALIVE", "30m")
        max_tokens = os.getenv("CHAT_MAX_TOKENS", "").strip()
        if max_tokens.isdigit():
            payload["options"] = {"num_predict": int(max_tokens)}
    headers = _llm_headers(config)
    async with httpx.AsyncClient(timeout=120.0, verify=config.verify_ssl) as http:
        r = await http.post(f"{config.api_base}/chat/completions", json=payload, headers=headers)
        if r.status_code >= 400:
            try:
                detail = r.json().get("error", {}).get("message") or r.text[:500]
            except Exception:
                detail = r.text[:500]
            raise RuntimeError(f"LLM API error {r.status_code}: {detail}")
        return r.json()


def _tool_calls_from_message(message: dict[str, Any]) -> list[dict[str, Any]]:
    calls = message.get("tool_calls") or []
    out: list[dict[str, Any]] = []
    for call in calls:
        fn = call.get("function") or {}
        args_raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
        except json.JSONDecodeError:
            args = {}
        out.append({
            "id": call.get("id"),
            "name": fn.get("name"),
            "arguments": args,
        })
    return out



def _trans_post_dry_run_from_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Return tx_args + transaction_id from a successful trans-post dry-run trace entry."""
    from eda_mcp_client.web.workflow_executor import _transaction_id, trans_post_dry_run_succeeded

    if not trans_post_dry_run_succeeded(entry):
        return None
    args = entry.get("arguments") or {}
    result = entry.get("result") or {}
    return {"tx_args": args, "transaction_id": _transaction_id(result)}


def _vnet_executor_payload_from_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Return full vnet executor chat payload embedded in a create_vnet_template tool result."""
    if entry.get("name") != "create_vnet_template" or entry.get("error"):
        return None
    result = entry.get("result") or {}
    sc = result.get("structuredContent") if isinstance(result, dict) else result
    if isinstance(sc, dict) and sc.get("workflow_pending"):
        return sc
    return None


def _trace_dry_run_success(trace: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return tx_args + transaction_id if trace already has a successful dry-run post."""
    from eda_mcp_client.web.workflow_executor import trace_has_successful_dry_run

    return trace_has_successful_dry_run(trace)


def _workflow_dry_run_chat_return(
    *,
    pname: str,
    dry_hit: dict[str, Any],
    trace: list[dict[str, Any]],
    reasoning_trace: list[dict[str, Any]],
    agent_steps: list[dict[str, Any]],
    user_messages: list[dict[str, str]],
    config: ChatConfig,
) -> dict[str, Any]:
    """Build chat response after a successful workflow dry-run (stop agent immediately)."""
    tid = dry_hit.get("transaction_id")
    tx_display = None
    if tid:
        tx_display = {
            "type": "text",
            "title": f"Transaction {tid}",
            "summary": f"dry-run transaction {tid}",
        }
    displays = [e["display"] for e in trace if e.get("display")]
    if tx_display:
        displays = [tx_display] + [d for d in displays if d]
    reply = (
        f"Dry-run submitted for workflow **{pname}**."
        + (f" Transaction ID: **{tid}**." if tid else "")
        + "\n\nReply **confirm** to apply (dryRun=false) or adjust args and run again."
    )
    return {
        "reply": reply,
        "reply_raw": "",
        "messages": user_messages,
        "tool_trace": trace,
        "reasoning_trace": reasoning_trace,
        "agent_steps": agent_steps,
        "formatted_tables": displays,
        "transaction_detail": tx_display,
        "workflow_pending": _workflow_pending_from_dry_run(pname, dry_hit),
        "model": config.model,
    }


def _workflow_pending_from_dry_run(pname: str, dry: dict[str, Any]) -> dict[str, Any]:
    pending: dict[str, Any] = {}
    if isinstance(dry.get("workflow_cr"), dict):
        pending["workflow_cr"] = dry["workflow_cr"]
        pending["workflow_create_tool"] = dry.get("workflow_create_tool")
        pending["workflow_definition"] = dry.get("workflow_definition")
    if dry.get("tx_args") is not None:
        pending["tx_args"] = dry.get("tx_args")
    if pname.startswith("workflow:"):
        pending.setdefault("workflow_definition", pname.split(":", 1)[1])
        pending["prompt"] = pname
    else:
        pending["prompt"] = pname
        if "workflow_cr" not in pending:
            args = (dry.get("tx_args") or {}).get("crs") or []
        if args and isinstance(args[0], dict):
            cr = (args[0].get("type") or {}).get("create", {}).get("value") or {}
            meta = cr.get("metadata") if isinstance(cr.get("metadata"), dict) else {}
            if meta.get("name"):
                pending["fabric_name"] = meta.get("name")
            if meta.get("namespace"):
                pending["fabric_namespace"] = meta.get("namespace")
    return pending



async def _run_workflow_definition_tool(
    client: Any,
    arguments: dict[str, Any],
    *,
    verify_ssl: bool,
) -> dict[str, Any]:
    dname = str(arguments.get("name") or "").strip()
    if not dname:
        raise ValueError("name is required for start_workflow")
    dargs = arguments.get("arguments") or {}
    if not isinstance(dargs, dict):
        dargs = {}
    dry_run = arguments.get("dry_run", True)
    if isinstance(dry_run, str):
        dry_run = dry_run.lower() not in ("false", "0", "no")

    async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
        return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

    result = await try_start_workflow(_exec, client, dname, dargs, dry_run=bool(dry_run))
    if not result:
        raise RuntimeError(f"Could not start workflow {dname}")
    return {"structuredContent": result, "display": _first_display_from_tool_result(result)}






async def _fallback_to_general_chat(
    config: ChatConfig,
    user_messages: list[dict[str, str]],
    *,
    trace: list[dict[str, Any]] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Fall back to general LLM chat instead of surfacing transaction validation errors."""
    resp = await _run_general_chat(config, user_messages)
    if trace:
        resp["tool_trace"] = trace + resp.get("tool_trace", [])
    if reason:
        steps = list(resp.get("agent_steps") or [])
        steps.insert(0, {
            "round": 0,
            "phase": "fallback",
            "reasoning": reason,
            "tools_planned": [],
        })
        resp["agent_steps"] = steps
    return resp



async def _inject_web_search(
    messages: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    query: str,
    *,
    verify_ssl: bool,
) -> bool:
    """Run web_search and append results to messages. Returns True on success."""
    try:
        search_result = await web_search(query, verify_ssl=verify_ssl)
        trace.append({
            "name": "web_search",
            "arguments": {"query": query},
            "round": 0,
            "result": search_result,
        })
        messages.append({
            "role": "system",
            "content": (
                f"Web search results for: {query}\n"
                f"{json.dumps(search_result, default=str)[:12000]}\n"
                f"{WEB_SEARCH_ANSWER_INSTRUCTION}"
            ),
        })
        return True
    except Exception as exc:  # noqa: BLE001
        trace.append({
            "name": "web_search",
            "arguments": {"query": query},
            "round": 0,
            "error": format_error(exc),
        })
        return False


def _last_user_message(user_messages: list[dict[str, str]]) -> str:
    for m in reversed(user_messages):
        if (m.get("role") or "").strip().lower() == "user" and (m.get("content") or "").strip():
            return m["content"].strip()
    return ""


async def _run_general_chat(
    config: "ChatConfig",
    user_messages: list[dict[str, str]],
    *,
    force_web_search_query: str | None = None,
) -> dict[str, Any]:
    """Answer non-EDA questions with the LLM only (optional web search). No workflow/transaction tools."""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": GENERAL_SYSTEM_PROMPT},
        *user_messages,
    ]
    trace: list[dict[str, Any]] = []
    prefetch_query = force_web_search_query
    if not prefetch_query and config.enable_web:
        from eda_mcp_client.web.query_resolver import plan_immediate_web_search

        prefetch_query = plan_immediate_web_search(_last_user_message(user_messages))
    web_search_done = False
    if prefetch_query and config.enable_web:
        web_search_done = await _inject_web_search(
            messages, trace, prefetch_query, verify_ssl=config.verify_ssl
        )
    general_tools = list(WEB_TOOLS) if config.enable_web and not web_search_done else []
    reasoning_trace: list[dict[str, Any]] = []
    agent_steps: list[dict[str, Any]] = []
    allowed = frozenset({"web_search", "fetch_url"})
    max_rounds = 1 if web_search_done else min(2, config.max_tool_rounds)

    for round_idx in range(max_rounds):
        tools = [] if web_search_done else general_tools
        tool_choice = "none" if web_search_done else "auto"
        data = await chat_completion(config, messages, tools, tool_choice=tool_choice)
        message = (data.get("choices") or [{}])[0].get("message") or {}
        messages.append(message)
        content = (message.get("content") or "").strip()
        tool_calls = _tool_calls_from_message(message)
        step: dict[str, Any] = {
            "round": round_idx + 1,
            "phase": "plan" if tool_calls else "answer",
            "reasoning": content,
            "tools_planned": [c["name"] for c in tool_calls if c.get("name")],
        }
        reasoning_trace.append({"round": round_idx + 1, "content": content, "tools": step["tools_planned"]})

        if not tool_calls:
            agent_steps.append(step)
            return {
                "reply": format_reply_markdown(content),
                "reply_raw": content,
                "messages": user_messages,
                "tool_trace": trace,
                "reasoning_trace": reasoning_trace,
                "agent_steps": agent_steps,
                "formatted_tables": [e["display"] for e in trace if e.get("display")],
                "model": config.model,
            }

        agent_steps.append(step)
        for call in tool_calls:
            name = (call.get("name") or "").strip()
            args = call.get("arguments") or {}
            entry: dict[str, Any] = {"name": name, "arguments": args, "round": round_idx + 1}
            if name not in allowed:
                entry["error"] = (
                    f"Tool `{name}` is not used for general questions. "
                    "Answer directly or use web_search if enabled."
                )
                trace.append(entry)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps({"error": entry["error"]}),
                })
                continue
            try:
                result = await execute_tool(None, name, args, verify_ssl=config.verify_ssl)
                entry["result"] = result
                entry["display"] = format_tool_display(name, result)
                if name == "web_search":
                    web_search_done = True
            except Exception as exc:  # noqa: BLE001
                entry["error"] = format_error(exc)
            trace.append(entry)
            tool_content = json.dumps(entry.get("result") or {"error": entry.get("error")}, default=str)[:12000]
            if name == "web_search" and entry.get("result"):
                tool_content = f"{tool_content}\n\n{WEB_SEARCH_ANSWER_INSTRUCTION}"
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id"),
                "content": tool_content,
            })

    return {
        "reply": "I could not complete that general question. Please try again.",
        "reply_raw": "",
        "messages": user_messages,
        "tool_trace": trace,
        "reasoning_trace": reasoning_trace,
        "agent_steps": agent_steps,
        "formatted_tables": [e["display"] for e in trace if e.get("display")],
        "model": config.model,
    }




_CHAT_META_RE = re.compile(
    r"\b(what|which)\b.{0,40}\b(llm|model|ai)\b|\bwhat\s+model\b|\bwhich\s+model\b|"
    r"\bwho\s+are\s+you\b|\bwhat\s+are\s+you\b",
    re.I,
)


def try_nokia_docs_guidance_reply(query: str) -> dict[str, Any] | None:
    from eda_mcp_client.web.nokia_docs import is_nokia_docs_guidance_query, nokia_doc_suggestions

    if not is_nokia_docs_guidance_query(query):
        return None
    suggestions = nokia_doc_suggestions(query, limit=6)
    if not suggestions:
        return None
    lines = [
        "Nokia platform documentation (SR Linux / SR OS 26.7) — relevant guide chapters:",
        "",
    ]
    for i, s in enumerate(suggestions, 1):
        lines.append(f"{i}. **{s['label']}** — {s.get('description', '')}")
        lines.append(f"   {s.get('url', '')}")
        lines.append("")
    reply = "\n".join(lines).strip()
    return {
        "reply": reply,
        "reply_raw": reply,
        "tool_trace": [],
        "reasoning_trace": [],
        "agent_steps": [{"round": 0, "phase": "nokia_docs_guidance", "reasoning": "Nokia docs catalog", "tools_planned": []}],
        "formatted_tables": [],
        "nokia_doc_suggestions": suggestions,
    }



def try_ip_prefix_catalog_reply(query: str) -> dict[str, Any] | None:
    """Full curated IP-prefix EQL catalog (filter further on the EQL tab)."""
    from eda_mcp_client.web.ip_prefix_catalog import (
        is_ip_prefix_catalog_query,
        ip_prefix_catalog_suggestions,
    )

    if not is_ip_prefix_catalog_query(query):
        return None
    suggestions = ip_prefix_catalog_suggestions(query, limit=None)
    if not suggestions:
        return None
    lines = [
        "IP-prefix query catalog — use the dropdown below to pick a base query (Run or Open in EQL tab).",
        "Open the **EQL** tab to filter further (node, NI, where). Manage entries via the collapsed **IP-prefix catalog** panel.",
        f"{len(suggestions)} curated option(s) available.",
    ]
    reply = chr(10).join(lines).strip()
    return {
        "reply": reply,
        "reply_raw": reply,
        "tool_trace": [],
        "reasoning_trace": [],
        "agent_steps": [{"round": 0, "phase": "ip_prefix_catalog", "reasoning": "IP-prefix catalog", "tools_planned": []}],
        "formatted_tables": [],
        "eql_suggestions": suggestions,
    }


def try_service_detail_guidance_reply(query: str) -> dict[str, Any] | None:
    """Runnable EQL options for generic service route / overlay asks."""
    from eda_mcp_client.web.service_detail import (
        is_service_detail_guidance_query,
        service_detail_suggestions,
    )

    if not is_service_detail_guidance_query(query):
        return None
    suggestions = service_detail_suggestions(query, limit=8)
    if not suggestions:
        return None
    lines = [
        "Service route detail — pick a query to run (overlay EVPN types 1–5, underlay route-table, or SROS mac/ip-prefix).",
        "Use **Run** below or open the **EQL** tab to refine filters (node, vnet, router).",
        "",
    ]
    for i, s in enumerate(suggestions, 1):
        lines.append(f"{i}. **{s['label']}** — {s.get('description') or s.get('reason', '')}")
        lines.append(f"   `{s['eql']}`")
        lines.append("")
    reply = "\n".join(lines).strip()
    return {
        "reply": reply,
        "reply_raw": reply,
        "tool_trace": [],
        "reasoning_trace": [],
        "agent_steps": [{"round": 0, "phase": "service_detail_guidance", "reasoning": "Service route registry", "tools_planned": []}],
        "formatted_tables": [],
        "eql_suggestions": suggestions,
    }


def try_eql_guidance_reply(query: str) -> dict[str, Any] | None:
    """Return EQL query options without executing them (how would I check …)."""
    from eda_mcp_client.web.eql_path_registry import is_eql_guidance_query, registry_suggestions

    if not is_eql_guidance_query(query):
        return None
    suggestions = registry_suggestions(query, limit=6)
    if not suggestions:
        return None
    lines = [
        "Here are EQL options you can run. Use **Run** in chat or open the **EQL** tab to edit and execute.",
        "",
    ]
    for i, s in enumerate(suggestions, 1):
        lines.append(f"{i}. **{s['label']}** — {s.get('description') or s['surface']}")
        lines.append(f"   `{s['eql']}`")
        lines.append("")
    reply = "\n".join(lines).strip()
    return {
        "reply": reply,
        "reply_raw": reply,
        "tool_trace": [],
        "reasoning_trace": [],
        "agent_steps": [{"round": 0, "phase": "eql_guidance", "reasoning": "EQL path registry", "tools_planned": []}],
        "formatted_tables": [],
        "eql_suggestions": suggestions,
    }


def try_chat_meta_reply(config: ChatConfig, query: str) -> dict[str, Any] | None:
    """Instant answer for which LLM/model powers chat (no MCP, no Ollama round-trip)."""
    if not _CHAT_META_RE.search((query or "").strip()):
        return None
    provider = os.getenv("CHAT_PROVIDER", "ollama")
    web = "enabled" if config.enable_web else "disabled"
    reply = (
        f"Chat is using **`{config.model}`** via **{provider}** at `{config.api_base}` "
        f"(web search {web}, agent mode `{config.agent_mode}`)."
    )
    return {
        "reply": reply,
        "reply_raw": reply,
        "tool_trace": [],
        "reasoning_trace": [],
        "agent_steps": [{"round": 0, "phase": "meta", "reasoning": "Chat config lookup", "tools_planned": []}],
        "formatted_tables": [],
    }


async def run_chat(
    config: ChatConfig,
    user_messages: list[dict[str, str]],
    mcp_tools: list[dict[str, Any]],
    with_mcp: Any,
    workflow_pending: dict[str, Any] | None = None,
    workflow_applied: dict[str, Any] | None = None,
) -> dict[str, Any]:
    last_user = ""
    for m in reversed(user_messages):
        if m.get("role") == "user" and m.get("content"):
            last_user = m["content"]
            break

    if is_workflow_undo_query(last_user) or parse_transaction_undo_command(last_user):
        undo_holder: dict[str, Any] = {}

        async def _undo_applied(client):
            result = await try_undo_workflow_applied(
                client, user_messages, workflow_applied=workflow_applied
            )
            if result:
                undo_holder["result"] = result

        try:
            await with_mcp(_undo_applied)
            if undo_holder.get("result"):
                resp = undo_holder["result"]
                resp.setdefault("messages", user_messages)
                resp.setdefault("model", config.model)
                return resp
        except Exception as exc:  # noqa: BLE001
            resp = build_sync_failure_chat_response(
                title="Could not undo transaction.",
                error=format_error(exc),
                tools=["revert/restore"],
                phase="undo",
                reasoning="Undo applied workflow",
            )
            resp["messages"] = user_messages
            resp["model"] = config.model
            return resp
        resp = build_sync_failure_chat_response(
            title="Could not undo transaction.",
            error=(
                "Revert/restore did not produce a result. Apply a workflow first, "
                "or specify a transaction ID (e.g. `revert 4087` or `restore 4087`)."
            ),
            tools=["revert/restore"],
            phase="undo",
            reasoning="Undo applied workflow",
        )
        resp["messages"] = user_messages
        resp["model"] = config.model
        return resp

    prior_for_route = user_messages[:-1] if len(user_messages) > 1 else []
    if is_affirmative_web_search_followup(last_user, prior_for_route):
        search = plan_web_search_followup(last_user, prior_for_route)
        return await _run_general_chat(
            config,
            user_messages,
            force_web_search_query=(search or {}).get("query"),
        )

    guidance = try_ip_prefix_catalog_reply(last_user) or try_service_detail_guidance_reply(last_user) or try_nokia_docs_guidance_reply(last_user) or try_eql_guidance_reply(last_user)
    if guidance:
        guidance["messages"] = user_messages
        guidance["model"] = config.model
        return guidance

    if should_route_general_chat(last_user, prior_for_route, [], workflow_agent=False):
        return await _run_general_chat(config, user_messages)

    if is_workflow_confirm_query(last_user):
        prior = user_messages[:-1] if len(user_messages) > 1 else []
        pending = workflow_pending or find_pending_workflow_from_messages(prior)
        if pending:
            confirm_holder: dict[str, Any] = {}

            async def _apply_confirm(client):
                async def _exec_tool(c, tool_name: str, tool_args: dict[str, Any]):
                    return await execute_tool(
                        c, tool_name, tool_args, verify_ssl=config.verify_ssl
                    )

                result = await try_apply_workflow_confirm(
                    _exec_tool, client, user_messages, workflow_pending=workflow_pending
                )
                if result:
                    confirm_holder["result"] = result

            try:
                await with_mcp(_apply_confirm)
                if confirm_holder.get("result"):
                    resp = confirm_holder["result"]
                    resp.setdefault("messages", user_messages)
                    resp.setdefault("model", config.model)
                    return resp
            except Exception as exc:  # noqa: BLE001
                resp = build_sync_failure_chat_response(
                    title="Could not apply pending workflow.",
                    error=format_error(exc),
                    tools=["trans-post-transaction"],
                    phase="apply",
                    reasoning="Apply pending fabric workflow",
                )
                resp["messages"] = user_messages
                resp["model"] = config.model
                return resp
            resp = build_sync_failure_chat_response(
                title="Could not apply pending workflow.",
                error="Confirm did not produce a result. Re-run the dry-run and try again.",
                tools=["trans-post-transaction"],
                phase="apply",
                reasoning="Apply pending workflow",
            )
            resp["messages"] = user_messages
            resp["model"] = config.model
            return resp

  # Fast intent router → prefetch, disambiguate, guidance, or agent
    intent = route_query(last_user, user_messages)
    prefetch_calls: list[dict[str, Any]] = (
        list(intent.tool_calls) if intent and intent.branch == "prefetch" else []
    )
    if intent and intent.branch == "guidance" and not prefetch_calls:
        reply = f"**Why:** {intent.reasoning}"
        return {
            "reply": reply,
            "reply_raw": "",
            "messages": user_messages,
            "tool_trace": [],
            "reasoning_trace": [{"round": 0, "content": intent.reasoning, "tools": []}],
            "agent_steps": [{"round": 0, "phase": "guidance", "reasoning": intent.reasoning, "tools_planned": []}],
            "formatted_tables": [],
            "eql_suggestions": intent.eql_suggestions,
            "model": config.model,
        }
    if not prefetch_calls:
        prefetch_calls = resolve_prefetch_calls(last_user, user_messages)
    if not prefetch_calls:
        vnet_prefetch = plan_vnet_template_prefetch(last_user)
        if vnet_prefetch:
            prefetch_calls = vnet_prefetch
        else:
            prompt_calls = plan_prompt_prefetch(normalize_run_query(last_user))
            if prompt_calls:
                prefetch_calls = prompt_calls

    workflow_agent = False
    workflow_trace: list[dict[str, Any]] = []
    wf_calls = [c for c in prefetch_calls if c.get("name") == "run_eda_prompt"]
    vnet_calls = [c for c in prefetch_calls if c.get("name") in ("create_vnet_template", "get_vnet_template_schema")]
    wfdef_calls = [c for c in prefetch_calls if c.get("name") in ("start_workflow", "run_eda_workflow_definition")]
    prefetch_calls = [
        c for c in prefetch_calls
        if c.get("name") not in ("run_eda_prompt", "start_workflow", "run_eda_workflow_definition", "create_vnet_template", "get_vnet_template_schema")
    ]

    if vnet_calls:
        vcall = vnet_calls[0]
        if vcall.get("name") == "get_vnet_template_schema":
            schema = template_schema()
            return {
                "reply": f"**VirtualNetwork template** (`{schema.get('template')}`) — see table for exposed fields.",
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": [],
                "reasoning_trace": [],
                "agent_steps": [],
                "formatted_tables": [{
                    "type": "text",
                    "title": "VNet template schema",
                    "summary": schema.get("template"),
                    "markdown": str(schema),
                }],
                "model": config.model,
            }
        vnet_holder: dict[str, Any] = {}

        async def _try_vnet(client):
            async def _exec_tool(c, tool_name: str, tool_args: dict[str, Any]):
                return await execute_tool(c, tool_name, tool_args, verify_ssl=config.verify_ssl)
            det = await try_vnet_template_from_args(_exec_tool, client, vcall.get("arguments") or {})
            if det:
                vnet_holder["result"] = det

        try:
            await with_mcp(_try_vnet)
            if vnet_holder.get("result"):
                det = vnet_holder["result"]
                det.setdefault("messages", user_messages)
                det.setdefault("model", config.model)
                return det
        except Exception as exc:
            return {
                "reply": f"**VirtualNetwork template failed.** {format_error(exc)}",
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": [],
                "reasoning_trace": [],
                "agent_steps": [],
                "formatted_tables": [],
                "model": config.model,
            }

    if wfdef_calls:
        wf_call = wfdef_calls[0]
        wf_args = wf_call.get("arguments") or {}
        dname = str(wf_args.get("name") or "").strip()
        dargs = wf_args.get("arguments") or {}
        wfdef_holder: dict[str, Any] = {}

        async def _try_wfdef(client):
            async def _exec_tool(c, tool_name: str, tool_args: dict[str, Any]):
                return await execute_tool(
                    c, tool_name, tool_args, verify_ssl=config.verify_ssl
                )

            dry_run = wf_args.get("dry_run", False)
            if isinstance(dry_run, str):
                dry_run = dry_run.lower() not in ("false", "0", "no")
            det = await try_start_workflow(_exec_tool, client, dname, dargs, dry_run=bool(dry_run))
            if det:
                wfdef_holder["result"] = det

        try:
            await with_mcp(_try_wfdef)
            if wfdef_holder.get("result"):
                det = wfdef_holder["result"]
                det.setdefault("messages", user_messages)
                det.setdefault("model", config.model)
                det["tool_trace"] = workflow_trace + det.get("tool_trace", [])
                return det
        except Exception as _wf_exc:  # noqa: BLE001
            return {
                "reply": f"**Workflow definition `{dname}` failed.** {format_error(_wf_exc)}",
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": workflow_trace,
                "reasoning_trace": [],
                "agent_steps": [],
                "formatted_tables": [],
                "model": config.model,
            }


    if wf_calls:
        wf_call = wf_calls[0]
        wf_args = wf_call.get("arguments") or {}
        pname = str(wf_args.get("name") or "").strip()
        pargs = wf_args.get("arguments") or {}

        # Fabric workflows: deterministic executor ONLY — never LLM agent (avoids duplicate dry-runs).
        if pname in ("create-fabric", "deploy-fabric"):
            if not (pargs.get("fabric_name") and pargs.get("fabric_namespace")):
                return {
                    "reply": (
                        f"**Workflow `{pname}` requires `fabric_name` and `fabric_namespace`.**\n\n"
                        f"Example: `run {pname} fabric_name=my-fabric fabric_namespace=eda`"
                    ),
                    "reply_raw": "",
                    "messages": user_messages,
                    "tool_trace": workflow_trace,
                    "reasoning_trace": [],
                    "agent_steps": [],
                    "formatted_tables": [],
                    "model": config.model,
                }
            det_holder: dict[str, Any] = {}

            async def _try_deterministic_early(client):
                async def _exec_tool(c, tool_name: str, tool_args: dict[str, Any]):
                    return await execute_tool(
                        c, tool_name, tool_args, verify_ssl=config.verify_ssl
                    )

                det = await try_deterministic_workflow(_exec_tool, client, pname, pargs)
                if det:
                    det_holder["result"] = det

            try:
                await with_mcp(_try_deterministic_early)
                if det_holder.get("result"):
                    det = det_holder["result"]
                    det.setdefault("messages", user_messages)
                    det.setdefault("model", config.model)
                    det["tool_trace"] = workflow_trace + det.get("tool_trace", [])
                    return det
                return {
                    "reply": f"**Workflow `{pname}` failed.** Executor did not return a result. Check MCP connectivity.",
                    "reply_raw": "",
                    "messages": user_messages,
                    "tool_trace": workflow_trace,
                    "reasoning_trace": [],
                    "agent_steps": [],
                    "formatted_tables": [],
                    "model": config.model,
                }
            except Exception as _det_exc:  # noqa: BLE001
                workflow_trace.append({
                    "name": "workflow_executor",
                    "phase": "executor",
                    "error": format_error(_det_exc),
                })
                return {
                    "reply": f"**Workflow `{pname}` failed.** {format_error(_det_exc)}",
                    "reply_raw": "",
                    "messages": user_messages,
                    "tool_trace": workflow_trace,
                    "reasoning_trace": [],
                    "agent_steps": [{"round": 0, "phase": "executor", "reasoning": format_error(_det_exc), "tools_planned": []}],
                    "formatted_tables": [],
                    "model": config.model,
                }

        try:
            async def _load_prompt(client):
                return await execute_tool(
                    client,
                    "run_eda_prompt",
                    {"name": pname, "arguments": pargs},
                    verify_ssl=config.verify_ssl,
                )

            prompt_result = await with_mcp(_load_prompt)
            workflow_text = format_workflow_prompt(prompt_result)

            workflow_trace.append({
                "name": "run_eda_prompt",
                "arguments": wf_args,
                "round": 0,
                "phase": "workflow-load",
                "result": {"name": pname, "loaded": True, "arg_keys": list(pargs.keys())},
            })
        except Exception as exc:  # noqa: BLE001
            return {
                "reply": f"Failed to load workflow `{pname}`: {format_error(exc)}",
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": [],
                "reasoning_trace": [],
                "agent_steps": [],
                "formatted_tables": [],
                "model": config.model,
            }

        resolved_mcp_tools = await resolve_mcp_tools_for_chat(mcp_tools, with_mcp)
        tools = build_workflow_tool_catalog(
            LOCAL_TOOLS, resolved_mcp_tools, enable_web=False, web_tools=WEB_TOOLS
        )
        workflow_agent = True
        discovery_lines: list[str] = []
        for disc in discovery_calls_for(pname):
            dname = disc["name"]
            dargs = disc.get("arguments") or {}
            dentry: dict[str, Any] = {
                "name": dname,
                "arguments": dargs,
                "round": 0,
                "phase": "discovery",
            }
            try:
                async def _discover(client, tool_name: str = dname, tool_args: dict[str, Any] = dargs):
                    return await execute_tool(
                        client, tool_name, tool_args, verify_ssl=config.verify_ssl
                    )

                disc_result = await with_mcp(_discover)
                disc_compressed = compress_tool_result(dname, disc_result)
                dentry["result"] = disc_compressed
                if isinstance(disc_result, dict) and disc_result.get("isError"):
                    dentry["error"] = _mcp_error_text(disc_result)
                    dentry["error_detail"] = json.dumps(disc_result, default=str)[:12000]
                discovery_lines.append(summarize_discovery_result(dname, disc_compressed))
            except Exception as exc:  # noqa: BLE001
                dentry["error"] = format_error(exc)
            workflow_trace.append(dentry)

        system = build_system_prompt(resolved_mcp_tools, last_user) + WORKFLOW_MODE_APPENDIX + workflow_appendix_for(pname)
        system += f"\n\n## Workflow `{pname}`\n{workflow_text}"
        if discovery_lines:
            system += "\n\n## Cluster discovery (prefetched)\n" + "\n".join(discovery_lines)
        prior = user_messages[:-1] if user_messages else []
        execute_msg = (
            f"Execute the `{pname}` workflow now using MCP tools. "
            f"Discover missing values from the cluster. Original request: {last_user}"
        )
        messages = [{"role": "system", "content": system}, *prior, {"role": "user", "content": execute_msg}]
    else:
        resolved_mcp_tools = await resolve_mcp_tools_for_chat(mcp_tools, with_mcp)
        system = build_system_prompt(resolved_mcp_tools, last_user)
        if config.is_full_agent:
            system += (
                "\n\n**Agent mode: full** — prefetch is disabled. You must choose and call tools "
                "yourself, interpret results, and call more tools until the question is answered."
            )
        messages = [{"role": "system", "content": system}]
        messages.extend(user_messages)
    if prefetch_calls and prefetch_calls[0].get("name") == "_disambiguate_platform":
        from eda_mcp_client.web.eql_filters import build_view_eql
        from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

        args = prefetch_calls[0].get("arguments") or {}
        opts = args.get("options") or []
        reason = prefetch_calls[0].get("_reason") or "Choose platform"
        eql_suggestions = []
        for o in opts:
            view = VIEWS_BY_KEY.get(o.get("view", ""))
            if not view:
                continue
            eql_suggestions.append({
                "label": o.get("label", view.label),
                "description": o.get("cli", view.description),
                "eql": build_view_eql(view, None),
                "tool": "query_eda_view",
                "arguments": {"view": view.key, "filters": {}},
            })
        reply = f"**Why:** {reason}\n\n**Platform?** SR Linux and SR OS use different commands for EVPN IP-prefix routes. Pick one:"
        return {
            "reply": reply,
            "reply_raw": "",
            "messages": user_messages,
            "tool_trace": [],
            "reasoning_trace": [{"round": 0, "content": reason, "tools": []}],
            "agent_steps": [{"round": 0, "phase": "disambiguate", "reasoning": reason, "tools_planned": []}],
            "formatted_tables": [],
            "eql_suggestions": eql_suggestions,
            "model": config.model,
        }

    if prefetch_calls and prefetch_calls[0].get("name") == "_cli_to_eql":
        args = prefetch_calls[0].get("arguments") or {}
        suggestions = list(args.get("suggestions") or [])
        reason = prefetch_calls[0].get("_reason") or args.get("reasoning") or "CLI→EQL"
        cli = args.get("cli") or ""
        platform = args.get("platform") or "unknown"
        if suggestions:
            top = suggestions[0]
            flags = []
            if top.get("cli_only"):
                flags.append("CLI-only (proxy)")
            if top.get("counter_only"):
                flags.append("counter-only")
            flag_txt = f" — {', '.join(flags)}" if flags else ""
            reply = (
                f"**Why:** {reason}\n\n"
                f"**CLI** (`{platform}`): `{cli}`\n\n"
                f"**EQL**{flag_txt}:\n`{top.get('eql')}`\n\n"
                "Use **Run** to execute, **Open in EQL tab**, or **Save as alias**."
            )
        else:
            reply = (
                f"**Why:** {reason}\n\n"
                f"No EQL mapping found for `{cli}`. "
                "Try a more specific CLI (include `evpn ip-prefix` / `mac` / `auto-disc`) "
                "or browse aliases on the EQL tab."
            )
        return {
            "reply": reply,
            "reply_raw": "",
            "messages": user_messages,
            "tool_trace": [],
            "reasoning_trace": [{"round": 0, "content": reason, "tools": ["_cli_to_eql"]}],
            "agent_steps": [{
                "round": 0,
                "phase": "cli_to_eql",
                "reasoning": reason,
                "tools_planned": ["_cli_to_eql"],
            }],
            "formatted_tables": [],
            "eql_suggestions": suggestions,
            "cli_to_eql": args,
            "model": config.model,
        }

    if prefetch_calls and prefetch_calls[0].get("name") == "_suggestions":
        args = prefetch_calls[0].get("arguments") or {}
        sug_data = args.get("suggestions") or []
        suggestions = [Suggestion(s["resource_type"], s["label"], s["hint"]) for s in sug_data]
        preamble = args.get("preamble") or "Your query matches several resource types."
        reply = format_suggestions_markdown(suggestions, preamble)
        return {
            "reply": reply,
            "reply_raw": "",
            "messages": user_messages,
            "tool_trace": [],
            "reasoning_trace": [{"round": 0, "content": "Ambiguous query — returning suggestions", "tools": []}],
            "agent_steps": [{"round": 0, "phase": "suggest", "reasoning": reply, "tools_planned": []}],
            "formatted_tables": [],
            "suggestions": [{"resource_type": s.resource_type, "label": s.label, "hint": s.hint} for s in suggestions],
            "model": config.model,
        }

    if prefetch_calls:
        trace: list[dict[str, Any]] = []
        reasoning_trace: list[dict[str, Any]] = [{
            "round": 0,
            "content": f"Prefetch: {prefetch_calls[0]['name']}",
            "tools": [c["name"] for c in prefetch_calls],
        }]
        agent_steps: list[dict[str, Any]] = [{
            "round": 0,
            "phase": "prefetch",
            "reasoning": (intent.reasoning if intent else None) or prefetch_calls[0].get("_reason") or "Matched query — fetching data directly",
            "tools_planned": [c["name"] for c in prefetch_calls],
        }]
        for call in prefetch_calls:
            name = call["name"] or ""
            args = call["arguments"] or {}
            entry: dict[str, Any] = {"name": name, "arguments": args, "round": 0}
            try:
                async def _prefetch(client, tool_name: str = name, tool_args: dict[str, Any] = args):
                    return await execute_tool(
                        client, tool_name, tool_args, verify_ssl=config.verify_ssl
                    )
                result = await with_mcp(_prefetch)
                compressed = compress_tool_result(name, result)
                entry["result"] = compressed
                entry["display"] = format_tool_display(name, result)
            except Exception as exc:  # noqa: BLE001
                entry["error"] = format_error(exc)
            trace.append(entry)
        displays = [e["display"] for e in trace if e.get("display")]
        errors = [e for e in trace if e.get("error")]
        if errors:
            return {
                "reply": f"**Query failed:** {errors[0]['error']}",
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": trace,
                "reasoning_trace": reasoning_trace,
                "agent_steps": agent_steps,
                "formatted_tables": displays,
                "model": config.model,
            }
        if trace and not any(e.get("error") for e in trace):
            if len(displays) > 1:
                reply = "\n\n".join(
                    f"**{d.get('title', 'Results')}** ? {d.get('summary') or d.get('markdown', 'Done.')}"
                    for d in displays
                )
            else:
                d = displays[-1] if displays else {}
                title = d.get("title", prefetch_calls[0]["name"])
                summary = d.get("summary") or "Done."
                pre = prefetch_calls[0].get("_reason") or ""
                eql_line = ""
                for e in trace:
                    sc = (e.get("result") or {}).get("structuredContent") or e.get("result") or {}
                    if isinstance(sc, dict) and sc.get("eql"):
                        eql_line = f"\n\n`{sc['eql']}`"
                        break
                if pre:
                    reply = f"**Why:** {pre}{eql_line}\n\n**{title}** — {summary}"
                else:
                    reply = f"**{title}** — {summary}{eql_line}"
            extra_suggestions = []
            if prefetch_calls and prefetch_calls[0].get("name") == "query_eda_view":
                pf_args = prefetch_calls[0].get("arguments") or {}
                pf_filters = pf_args.get("filters") or {}
                if pf_args.get("view") == "allocations" and not pf_filters.get("pool"):
                    from eda_mcp_client.web.query_resolver import allocation_pool_suggestions_from_display

                    for entry in trace:
                        disp = entry.get("display")
                        if disp:
                            extra_suggestions = [
                                {
                                    "resource_type": s.resource_type,
                                    "label": s.label,
                                    "hint": s.hint,
                                    "command": s.command,
                                }
                                for s in allocation_pool_suggestions_from_display(disp)
                            ]
                            if extra_suggestions:
                                break
            if not extra_suggestions and re.match(r"^\s*get\b", last_user or "", re.I):
                from eda_mcp_client.web.query_resolver import plan_list_query
                lp = plan_list_query(last_user)
                if lp and lp.suggestions:
                    extra_suggestions = [
                        {
                            "resource_type": s.resource_type,
                            "label": s.label,
                            "hint": s.hint,
                            "command": s.command,
                        }
                        for s in lp.suggestions
                    ]
            out = {
                "reply": reply,
                "reply_raw": "",
                "messages": user_messages,
                "tool_trace": trace,
                "reasoning_trace": reasoning_trace,
                "agent_steps": agent_steps,
                "formatted_tables": displays,
                "model": config.model,
            }
            if extra_suggestions:
                out["suggestions"] = extra_suggestions
            return out


    if should_route_general_chat(
        last_user,
        user_messages,
        prefetch_calls,
        workflow_agent=workflow_agent,
    ):
        return await _run_general_chat(config, user_messages)

    trace: list[dict[str, Any]] = list(workflow_trace)
    reasoning_trace: list[dict[str, Any]] = []
    agent_steps: list[dict[str, Any]] = []
    if workflow_agent:
        agent_steps.append({
            "round": 0,
            "phase": "workflow",
            "reasoning": "Loaded workflow — executing with agent",
            "tools_planned": ["trans-post-transaction", "list_eda_resources", "get_eda_cr"],
        })

    max_rounds = config.max_tool_rounds * 2 if workflow_agent else config.max_tool_rounds
    for round_idx in range(max_rounds):
        choice_tool = "auto"
        if (workflow_agent or config.is_full_agent) and round_idx == 0 and not any(e.get('round', 0) > 0 for e in trace):
            choice_tool = "required"
        agent_tools = (
            tools
            if workflow_agent
            else build_llm_tool_catalog(resolved_mcp_tools, enable_web=config.enable_web)
        )
        data = await chat_completion(config, messages, agent_tools, tool_choice=choice_tool)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        messages.append(message)

        content = (message.get("content") or "").strip()
        tool_calls = _tool_calls_from_message(message)
        auto_invoked = False
        if not tool_calls:
            tool_calls = parse_tool_calls_from_content(content)
        if not tool_calls and round_idx == 0 and not config.is_full_agent and not workflow_agent:
            tool_calls = auto_tool_calls_for_query(last_user)
            auto_invoked = bool(tool_calls)
        step: dict[str, Any] = {
            "round": round_idx + 1,
            "phase": "plan" if tool_calls else "answer",
            "reasoning": content,
            "tools_planned": [c["name"] for c in tool_calls if c.get("name")],
        }
        reasoning_trace.append({
            "round": round_idx + 1,
            "content": content,
            "tools": step["tools_planned"],
        })

        if not tool_calls:
            if is_json_tool_stub(content):
                tool_calls = parse_tool_calls_from_content(content)
            if not tool_calls:
                if workflow_agent and not content.strip() and round_idx < max_rounds - 1:
                    step["phase"] = "retry"
                    agent_steps.append(step)
                    messages.append({
                        "role": "user",
                        "content": (
                            "You must call MCP tools to execute this workflow — do not reply with prose only. "
                            "Call trans-post-transaction with ALL required fields: description, dryRun, crs. "
                            "Use dryRun=true first. crs must be an array; each item uses type.create.value "
                            "with the full Fabric CR (apiVersion, kind, metadata, spec). "
                            "See TRANS_POST_TRANSACTION_GUIDE in the system prompt for the exact JSON shape."
                        ),
                    })
                    continue
                step["phase"] = "answer"
                agent_steps.append(step)
                displays = [e["display"] for e in trace if e.get("display")]
                if workflow_agent and not content.strip():
                    err_bits = [e.get("error") for e in trace if e.get("error")]
                    hint = err_bits[-1] if err_bits else "The model returned no text and no tool calls."
                    pretty = (
                        f"**Workflow `{pname}` did not complete.** {hint} "
                        "See tool trace for details (expand trans-post-transaction if present)."
                    )
                    return {
                        "reply": pretty,
                        "reply_raw": content,
                        "messages": [m for m in messages[1:] if m.get("content") != EVAL_AFTER_TOOLS],
                        "tool_trace": trace,
                        "reasoning_trace": reasoning_trace,
                        "agent_steps": agent_steps,
                        "formatted_tables": displays,
                        "model": config.model,
                    }
                if is_json_tool_stub(content) and displays:
                    d = displays[-1]
                    pretty = f"**{d.get('title', 'Results')}** — {d.get('summary', '')}"
                elif is_json_tool_stub(content):
                    pretty = "Fetched data — see table below."
                else:
                    pretty = format_reply_markdown(content)
                return {
                    "reply": pretty,
                    "reply_raw": content,
                    "messages": [m for m in messages[1:] if m.get("content") != EVAL_AFTER_TOOLS],
                    "tool_trace": trace,
                    "reasoning_trace": reasoning_trace,
                    "agent_steps": agent_steps,
                    "formatted_tables": displays,
                    "model": config.model,
                }

        agent_steps.append(step)

        ordered_calls = sorted(
            tool_calls,
            key=lambda c: 0 if (c.get("name") or "") == "create_vnet_template" else 1,
        )
        for call in ordered_calls:
            name = call["name"] or ""
            args = call["arguments"] or {}
            from eda_mcp_client.web.tool_router import normalize_tool_call as _normalize_tool_call
            name, args = _normalize_tool_call(name, args)
            if name in LLM_EXCLUDED_TOOLS and not workflow_agent:
                if not is_intentional_workflow_query(last_user, user_messages):
                    return await _fallback_to_general_chat(
                        config,
                        user_messages,
                        trace=trace,
                        reason=(
                            f"Blocked workflow write tool `{name}` for a non-workflow query; "
                            "falling back to general chat."
                        ),
                    )
                entry = {
                    "name": name,
                    "arguments": args,
                    "round": round_idx + 1,
                    "error": f"Tool `{name}` is not available in this chat mode.",
                }
                trace.append(entry)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps({"error": entry["error"]}),
                })
                continue
            if (
                name in ("create_vnet_template", "trans-post-transaction")
                and _trace_dry_run_success(trace)
                and (
                    name == "create_vnet_template"
                    or coerce_dry_run((args or {}).get("dryRun"))
                )
            ):
                entry = {
                    "name": name,
                    "arguments": args,
                    "round": round_idx + 1,
                    "error": "Skipped duplicate dry-run — a dry-run transaction was already submitted this session.",
                }
                trace.append(entry)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps({"skipped": True, "reason": entry["error"]}),
                })
                continue
            if (
                is_workflow_confirm_query(last_user)
                and name == "trans-post-transaction"
                and not coerce_dry_run((args or {}).get("dryRun"))
            ):
                entry = {
                    "name": name,
                    "arguments": args,
                    "round": round_idx + 1,
                    "error": "Skipped duplicate apply — reply confirm to use the stored pending transaction.",
                }
                trace.append(entry)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps({"skipped": True, "reason": entry["error"]}),
                })
                continue
            if (
                name == "trans-post-transaction"
                and coerce_dry_run((args or {}).get("dryRun"))
                and _trace_dry_run_success(trace)
            ):
                entry = {
                    "name": name,
                    "arguments": args,
                    "round": round_idx + 1,
                    "error": "Skipped duplicate dry-run — a dry-run transaction was already submitted this session.",
                }
                trace.append(entry)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps({"skipped": True, "reason": entry["error"]}),
                })
                continue
            entry: dict[str, Any] = {"name": name, "arguments": args, "round": round_idx + 1}
            try:
                if name in LOCAL_ONLY_TOOLS or not _is_external_tool(name):
                    async def _run(
                        client,
                        tool_name: str = name,
                        tool_args: dict[str, Any] = args,
                    ):
                        return await execute_tool(
                            client, tool_name, tool_args, verify_ssl=config.verify_ssl
                        )

                    result = await with_mcp(_run)
                else:
                    result = await execute_tool(
                        None, name, args, verify_ssl=config.verify_ssl
                    )
                compressed = compress_tool_result(name, result)
                entry["result"] = compressed
                entry["display"] = format_tool_display(name, result)
                if isinstance(result, dict) and result.get("isError"):
                    err = _mcp_error_text(result)
                    entry["error"] = err
                    entry["error_detail"] = json.dumps(result, default=str)[:12000]
                result_text = json.dumps(compressed, default=str)
                if len(result_text) > 16000:
                    result_text = result_text[:16000] + "\n…(truncated)"
            except Exception as exc:  # noqa: BLE001
                entry["error"] = format_error(exc)
                result_text = json.dumps({"error": format_error(exc)})
                if (
                    not workflow_agent
                    and name in ("trans-post-transaction", *WORKFLOW_WRITE_TOOLS)
                    and is_transaction_validation_error(entry["error"])
                    and not is_intentional_workflow_query(last_user, user_messages)
                ):
                    return await _fallback_to_general_chat(
                        config,
                        user_messages,
                        trace=trace + [entry],
                        reason="Transaction validation failed for a general query; using general chat.",
                    )
            trace.append(entry)
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id"),
                "content": result_text,
            })
            if name == "create_vnet_template" and not entry.get("error"):
                payload = _vnet_executor_payload_from_entry(entry)
                if payload:
                    det = dict(payload)
                    det.setdefault("messages", user_messages)
                    det.setdefault("model", config.model)
                    det["tool_trace"] = [
                        e for e in trace if e.get("name") != "create_vnet_template"
                    ] + (payload.get("tool_trace") or [])
                    return det
            if (
                workflow_agent
                and name == "trans-post-transaction"
                and coerce_dry_run((args or {}).get("dryRun"))
                and not entry.get("error")
            ):
                dry_hit = _trans_post_dry_run_from_entry(entry)
                if not dry_hit:
                    from eda_mcp_client.web.workflow_executor import (
                        _transaction_id as _tx_id_from_result,
                        trans_post_transaction_succeeded,
                    )
                    if trans_post_transaction_succeeded(entry.get("result"), dry_run=True):
                        dry_hit = {
                            "tx_args": args,
                            "transaction_id": _tx_id_from_result(entry.get("result")),
                        }
                if dry_hit:
                    return _workflow_dry_run_chat_return(
                        pname=pname,
                        dry_hit=dry_hit,
                        trace=trace,
                        reasoning_trace=reasoning_trace,
                        agent_steps=agent_steps,
                        user_messages=user_messages,
                        config=config,
                    )

        if auto_invoked and trace and not config.is_full_agent and not workflow_agent:
            last_display = trace[-1].get("display")
            if last_display and last_display.get("type") == "table":
                title = last_display.get("title", "Results")
                summary = last_display.get("summary", "")
                return {
                    "reply": f"**{title}** — {summary}",
                    "reply_raw": content,
                    "messages": [m for m in messages[1:] if m.get("content") != EVAL_AFTER_TOOLS],
                    "tool_trace": trace,
                    "reasoning_trace": reasoning_trace,
                    "agent_steps": agent_steps,
                    "formatted_tables": [e["display"] for e in trace if e.get("display")],
                    "model": config.model,
                }

        if workflow_agent:
            dry_hit = _trace_dry_run_success(trace)
            if dry_hit:
                tx_display = None
                tid = dry_hit.get("transaction_id")
                if tid:

                    async def _fetch_tx(client):
                        return await execute_tool(
                            client,
                            "get_eda_transaction_detail",
                            {"transaction_id": tid},
                            verify_ssl=config.verify_ssl,
                        )

                    try:
                        tx_res = await with_mcp(_fetch_tx)
                        from eda_mcp_client.web.formatters import format_transaction_detail_display

                        tx_display = format_transaction_detail_display(tx_res, int(tid))
                    except Exception:  # noqa: BLE001
                        tx_display = None
                displays = [e["display"] for e in trace if e.get("display")]
                if tx_display:
                    displays = [tx_display] + [d for d in displays if d]
                reply = (
                    f"Dry-run submitted for workflow **{pname}**."
                    + (f" Transaction ID: **{tid}**." if tid else "")
                    + "\n\nReply **confirm** to apply (dryRun=false) or adjust args and run again."
                )
                if tx_display and tx_display.get("summary"):
                    reply += f"\n\n**Transaction detail:** {tx_display['summary']}"
                return {
                    "reply": reply,
                    "reply_raw": "",
                    "messages": user_messages,
                    "tool_trace": trace,
                    "reasoning_trace": reasoning_trace,
                    "agent_steps": agent_steps,
                    "formatted_tables": displays,
                    "transaction_detail": tx_display,
                    "workflow_pending": _workflow_pending_from_dry_run(pname, dry_hit),
                    "model": config.model,
                }

        messages.append({"role": "user", "content": EVAL_AFTER_TOOLS})
        agent_steps.append({
            "round": round_idx + 1,
            "phase": "evaluate",
            "reasoning": "Review tool results and decide next step",
            "tools_planned": [],
        })

    return {
        "reply": "Reached the maximum agent steps. Partial results are in tool trace — try a narrower question.",
        "messages": [m for m in messages[1:] if m.get("content") != EVAL_AFTER_TOOLS],
        "tool_trace": trace,
        "reasoning_trace": reasoning_trace,
        "agent_steps": agent_steps,
        "formatted_tables": [e["display"] for e in trace if e.get("display")],
        "model": config.model,
    }
