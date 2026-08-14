"""Unified fast intent router — single entry for chat prefetch vs guidance vs agent."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from eda_mcp_client.web.query_resolver import (
    is_eda_query,
    resolve_prefetch_calls,
    should_route_general_chat,
)


@dataclass
class IntentResult:
    """Outcome of routing a user message before the LLM."""

    branch: str  # prefetch | disambiguate | guidance | general | agent
    reasoning: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    eql_suggestions: list[dict[str, Any]] = field(default_factory=list)


def _reason_from_calls(calls: list[dict[str, Any]]) -> str:
    if not calls:
        return ""
    for call in calls:
        r = call.get("_reason")
        if r:
            return str(r)
    name = calls[0].get("name") or "tool"
    view = (calls[0].get("arguments") or {}).get("view")
    if view:
        return f"Prefetch: {name} → view {view}"
    return f"Prefetch: {name}"


def _eda_guidance_suggestions(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Closest EQL/view options when prefetch did not match."""
    from eda_mcp_client.web.eql_path_registry import registry_suggestions
    from eda_mcp_client.web.ip_prefix_catalog import (
        is_ip_prefix_catalog_query,
        ip_prefix_catalog_suggestions,
    )
    from eda_mcp_client.web.service_detail import service_detail_suggestions

    if is_ip_prefix_catalog_query(query):
        return ip_prefix_catalog_suggestions(query, limit=None)

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for src in (registry_suggestions(query, limit=limit), service_detail_suggestions(query, limit=limit)):
        for item in src:
            eql = item.get("eql") or item.get("key") or ""
            if eql in seen:
                continue
            seen.add(eql)
            out.append(item)
            if len(out) >= limit:
                return out
    return out


def route_query(query: str, prior_messages: list[dict] | None = None) -> IntentResult:
    """Fast intent router (<1ms): prefetch, disambiguate, guidance, general, or agent."""
    from eda_mcp_client.web.prompt_tools import normalize_run_query

    q = normalize_run_query((query or "").strip())
    prior = prior_messages or []

    if not is_eda_query(q, prior) and should_route_general_chat(q, prior, [], workflow_agent=False):
        return IntentResult(
            branch="general",
            reasoning="General knowledge — no EDA/MCP tools needed",
            tool_calls=[],
        )

    calls = resolve_prefetch_calls(q, prior)
    if calls:
        name = calls[0].get("name") or ""
        if name == "_disambiguate_platform":
            return IntentResult(
                branch="disambiguate",
                reasoning=_reason_from_calls(calls),
                tool_calls=calls,
            )
        if name == "_cli_to_eql":
            args = calls[0].get("arguments") or {}
            return IntentResult(
                branch="prefetch",
                reasoning=_reason_from_calls(calls),
                tool_calls=calls,
                eql_suggestions=list(args.get("suggestions") or []),
            )
        return IntentResult(
            branch="prefetch",
            reasoning=_reason_from_calls(calls),
            tool_calls=calls,
        )

    if is_eda_query(q, prior):
        suggestions = _eda_guidance_suggestions(q)
        if suggestions:
            labels = ", ".join(s.get("label", "?") for s in suggestions[:3])
            return IntentResult(
                branch="guidance",
                reasoning=(
                    f"No exact prefetch rule matched. Closest EDA paths: {labels}. "
                    "Pick a suggestion below or refine the query (add node name, platform srl/sros, or view)."
                ),
                tool_calls=[],
                eql_suggestions=suggestions,
            )
        return IntentResult(
            branch="agent",
            reasoning="EDA query with no prefetch or registry match — using LLM + MCP tools",
            tool_calls=[],
        )

    return IntentResult(
        branch="agent",
        reasoning="Unclassified query — using LLM (prefetch mode may still avoid tools if possible)",
        tool_calls=[],
    )
