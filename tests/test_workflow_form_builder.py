"""Tests for workflow prompt form schema builder."""
from eda_mcp_client.web.workflow_form_builder import (
    form_values_to_workflow_args,
    schema_fields_for_prompt,
    is_diagnostic_prompt,
    enrich_prompt_entry,
    ADDRESS_FAMILY_OPTIONS,
)


def test_islping_schema_has_required_fields():
    fields = schema_fields_for_prompt("islping")
    names = [f["name"] for f in fields]
    assert "namespace" in names
    assert "fabric" in names
    assert "addressFamily" in names
    assert "count" in names
    assert "interSwitchLinks" in names
    assert "timeout" in names
    af = next(f for f in fields if f["name"] == "addressFamily")
    assert af["widget"] == "select"
    assert len(af["options"]) == 3
    assert af["default"] == "3"


def test_islping_form_to_workflow_args():
    args = form_values_to_workflow_args("islping", {
        "namespace": "eda",
        "fabric": "pod-1",
        "addressFamily": "3",
        "count": "1",
        "interSwitchLinks": "isl-1,isl-2",
        "timeout": "5",
    })
    assert args["namespace"] == "eda"
    assert args["fabric"] == "pod-1"
    assert args["addressFamily"] == 3
    assert args["count"] == 1
    assert args["timeout"] == 5
    assert args["interSwitchLinks"] == ["isl-1", "isl-2"]


def test_is_diagnostic_prompt():
    assert is_diagnostic_prompt("islping")
    assert is_diagnostic_prompt("edgeping")
    assert not is_diagnostic_prompt("deploy-fabric")


def test_enrich_diagnostic_prompt_entry():
    entry = enrich_prompt_entry({
        "name": "islping",
        "title": "ISL Ping",
        "description": "d",
        "arguments": [],
    }, [{
        "metadata": {"name": "fabrics-islping"},
        "spec": {"flowDefinitionResource": {"kind": "IslPing"}},
    }])
    assert entry["run_mode"] == "start_workflow"
    assert entry["workflow_definition"] == "fabrics-islping"
    assert len(entry["form_schema"]) >= 6
