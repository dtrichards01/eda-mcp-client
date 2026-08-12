"""Fabrics overview routing and display."""
from eda_mcp_client.web.fabric_detail import (
    is_fabric_detail_query,
    is_fabrics_overview_query,
    parse_fabrics_overview_filters,
    plan_fabric_followup_from_context,
)
from eda_mcp_client.web.fabrics_overview import (
    FabricsOverviewFilters,
    apply_fabric_filters,
    build_fabric_groups,
    format_fabrics_overview_display,
)
from eda_mcp_client.web.query_resolver import plan_list_query


def test_show_fabrics_routes_to_overview():
    assert is_fabrics_overview_query("show fabrics")
    plan = plan_list_query("show fabrics")
    assert plan and plan.tool_calls[0]["arguments"]["view"] == "fabrics_overview"


def test_fabric_detail_routes_to_overview_with_filter():
    assert is_fabric_detail_query("show fabric pod-1 detail")
    filt = parse_fabrics_overview_filters("show fabric pod-1 detail")
    assert filt.name == "pod-1"


def test_fabric_pod_detail_without_fabric_keyword():
    assert is_fabric_detail_query("pod-1 detail")


def test_generic_fabric_cr_detail_not_fabric_overview():
    assert not is_fabric_detail_query("details of fabric my-fabric-1")


def test_build_fabric_groups_health():
    fabrics = [{"metadata": {"name": "pod-1", "namespace": "eda"}, "status": {"operationalState": "Healthy"}}]
    groups = build_fabric_groups(fabrics, {}, {})
    assert groups[0]["name"] == "pod-1"
    assert groups[0]["health"]["level"] in ("healthy", "unknown")


def test_format_fabric_cards():
    payload = {
        "display_mode": "cards",
        "filters": {},
        "groups": {"fabrics": [{"name": "pod-1", "namespace": "eda", "health": {"level": "healthy", "label": "Healthy"}, "chips": [], "components": []}]},
        "fabric_count": 1,
    }
    disp = format_fabrics_overview_display(payload)
    assert disp["type"] == "fabric_cards"
    assert disp["fabrics"][0]["name"] == "pod-1"


def test_apply_fabric_filter():
    groups = [{"name": "pod-1", "namespace": "eda"}, {"name": "pod-2", "namespace": "eda"}]
    out = apply_fabric_filters(groups, FabricsOverviewFilters(name="pod-1"))
    assert len(out) == 1


def test_fabric_followup_show_pod():
    prior = [
        {"role": "user", "content": "show fabrics"},
        {"role": "assistant", "content": "**Fabrics Overview** — 3 fabric(s)\n\n- **pod-1** (`Healthy`) · 14 parts"},
    ]
    plan = plan_fabric_followup_from_context("show pod-1", prior)
    assert plan is not None
    assert plan.tool_calls[0]["arguments"]["filters"]["name"] == "pod-1"


def test_build_fabric_groups_compare_summary():
    fabrics = [{"metadata": {"name": "pod-1", "namespace": "eda"}, "status": {"operationalState": "Healthy"}}]
    sub = {
        "defaultinterface": [{"metadata": {"name": "if-1", "labels": {"eda.nokia.com/fabric": "pod-1"}}, "status": {"operState": "up"}}],
        "defaultbgppeer": [],
        "defaultbgpgroup": [],
        "isl": [],
        "interface": [],
    }
    groups = build_fabric_groups(fabrics, {}, sub)
    summary = groups[0]["compare_summary"]
    assert summary["counts"]["DefaultInterface"] == 1
    assert summary["oper"]["ok"] == 1
