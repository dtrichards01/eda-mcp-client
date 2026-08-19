"""Tests for workflow prompt form schema builder."""
from eda_mcp_client.web.workflow_form_builder import (
    resolve_workflow_definition_for_prompt,
    form_values_to_workflow_args,
    normalize_workflow_input_args,
    schema_fields_for_prompt,
    is_diagnostic_prompt,
    enrich_prompt_entry,
    ADDRESS_FAMILY_OPTIONS,
)


def test_islping_schema_has_required_fields():
    fields = schema_fields_for_prompt("islping")
    names = [f["name"] for f in fields]
    assert "namespace" in names
    assert "addressFamily" in names
    assert "count" in names
    assert "isls" in names
    assert "islSelectors" in names
    assert "timeoutSeconds" in names
    af = next(f for f in fields if f["name"] == "addressFamily")
    assert af["widget"] == "select"
    assert len(af["options"]) == 3
    assert af["default"] == "DualStack"


def test_islping_form_to_workflow_args():
    args = form_values_to_workflow_args("islping", {
        "namespace": "eda",
        "fabric": "pod-1",
        "addressFamily": "DualStack",
        "count": "1",
        "fabric": "pod-1",
        "isls": "isl-1,isl-2",
        "timeoutSeconds": "5",
    })
    assert args["namespace"] == "eda"
    assert args["islSelectors"] == ["fabric = pod-1"]
    assert args["addressFamily"] == "DualStack"
    assert args["count"] == 1
    assert args["timeoutSeconds"] == 5
    assert args["isls"] == ["isl-1", "isl-2"]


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

def test_address_family_labels_clean():
    labels = [o["label"] for o in ADDRESS_FAMILY_OPTIONS]
    assert labels == ["IPv4", "IPv6", "Dual stack"]
    assert "???" not in " ".join(labels)


def test_islping_schema_fabric_optional_dropdown():
    fields = schema_fields_for_prompt("islping")
    fabric = next(f for f in fields if f["name"] == "fabric")
    assert fabric["required"] is False
    assert fabric["widget"] == "fabric"


def test_normalize_islping_fabric_to_selector():
    args = normalize_workflow_input_args("islping", {"namespace": "eda", "fabric": "pod-1"})
    assert args["islSelectors"] == ["fabric = pod-1"]
    assert "fabric" not in args

EXPECTED_FORM_REQUIRED: dict[str, frozenset[str]] = {
    "islping": frozenset({"namespace"}),
    "edgeping": frozenset({"namespace", "pingType"}),
    "ping": frozenset({"namespace", "targetAddress"}),
    "systemping": frozenset({"namespace"}),
    "routelookup": frozenset({"namespace", "address"}),
    "routetrace": frozenset({"namespace", "address", "networkInstance", "nodes"}),
    "attachmentlookup": frozenset({"namespace", "address"}),
    "checkdefaultbgppeers": frozenset({"namespace"}),
    "checkinterfaces": frozenset({"namespace"}),
}


def test_required_flags_per_diagnostic_workflow():
    for key, expected in EXPECTED_FORM_REQUIRED.items():
        fields = schema_fields_for_prompt(key)
        required = {f["name"] for f in fields if f.get("required")}
        assert required == expected, f"{key}: got {required}, want {expected}"


def test_islping_scope_fields_optional_in_form():
    fields = schema_fields_for_prompt("islping")
    optional_scope = {"fabric", "isls", "islSelectors"}
    for name in optional_scope:
        f = next(x for x in fields if x["name"] == name)
        assert f["required"] is False


def test_ping_form_maps_target_address():
    args = form_values_to_workflow_args("ping", {
        "namespace": "eda",
        "targetAddress": "10.0.0.1",
        "nodes": "leaf-1,leaf-2",
    })
    norm = normalize_workflow_input_args("ping", args)
    assert norm["targetAddress"] == "10.0.0.1"
    assert norm["nodes"] == ["leaf-1", "leaf-2"]

def test_resolve_workflow_definition_for_prompt_uses_kind_match():
    rows = [{
        "name": "oam-ping-gvk",
        "metadata": {"name": "oam-ping-gvk"},
        "spec": {"flowDefinitionResource": {"group": "oam.eda.nokia.com", "version": "v1", "kind": "Ping"}},
    }, {
        "name": "fabrics-islping",
        "metadata": {"name": "fabrics-islping"},
        "spec": {"flowDefinitionResource": {"group": "fabrics.eda.nokia.com", "version": "v1", "kind": "IslPing"}},
    }]
    assert resolve_workflow_definition_for_prompt("islping", rows) == "fabrics-islping"

