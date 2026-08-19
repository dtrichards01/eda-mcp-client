"""EQL full-output parity helpers."""
from eda_mcp_client.web.eql_filters import (
    eql_prefers_full_output,
    prepare_eql_for_execution,
    strip_eql_fields,
)
from eda_mcp_client.web.formatters import format_eql_result_display


def test_eql_prefers_full_output_ip_prefix_route():
    eql = (
        ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn"
        ".rib-in-out.rib-out-post.ip-prefix-route fields [ip-prefix, neighbor]"
    )
    assert eql_prefers_full_output(eql)
    assert "fields [" not in prepare_eql_for_execution(eql)


def test_strip_eql_fields_preserves_where():
    eql = ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route "
    eql += 'fields [ipv4-prefix] where (route-type = "bgp-evpn")'
    stripped = strip_eql_fields(eql)
    assert "fields [" not in stripped
    assert 'where (route-type = "bgp-evpn")' in stripped


def test_formatter_includes_all_row_keys():
    rows = [
        {
            ".namespace.node.name": "leaf-1",
            "ip-prefix": "10.0.0.0",
            "neighbor": "10.1.1.1",
            "route-distinguisher": "100:1",
            "valid-route": True,
        }
    ]
    disp = format_eql_result_display({"structuredContent": {"data": rows}})
    headers = disp["headers"]
    assert "route-distinguisher" in headers
    assert "valid-route" in headers

def test_prepare_strips_automated_alias_eql():
  """Aliases/shortcuts should run path-only even when stored EQL had fields."""
  from pathlib import Path
  import json

  data = json.loads(Path("data/eql_aliases.json").read_text())
  aliases = data.get("aliases", [])
  assert aliases, "expected aliases in data/eql_aliases.json"
  samples = [
    a for a in aliases
    if a.get("id") in ("normal-bgp-sessions", "sros-ldp-prefixes", "srl-arp-evpn")
  ]
  if len(samples) < 2:
    samples = aliases[:3]
  for entry in samples:
    stored = entry.get("eql") or ""
    assert "fields [" not in stored.lower(), f"alias {entry.get('id')} still has fields in store"
    # Simulate legacy stored form: re-add a fields clause and ensure execution strips it.
    legacy = stored + " fields [name]"
    prepared = prepare_eql_for_execution(legacy)
    assert "fields [" not in prepared.lower()


def test_prepare_preserves_user_fields():
  eql = ".namespace.resources.cr.core_eda_nokia_com.v1.toponode fields [name, .namespace.name]"
  assert "fields [" in prepare_eql_for_execution(eql, preserve_fields=True)
  assert "fields [" not in prepare_eql_for_execution(eql)


def test_ip_prefix_catalog_shortcuts_path_only():
  from eda_mcp_client.web.ip_prefix_catalog import list_entries

  entries = list_entries(enabled_only=False)
  assert entries, "expected ip prefix catalog entries"
  with_fields = [e for e in entries if "fields [" in (e.get("eql") or "").lower()]
  assert not with_fields, f"catalog entries should be path-only: {[e.get('id') for e in with_fields[:5]]}"
  sample = entries[0]
  legacy = (sample.get("eql") or "") + " fields [ipv4-prefix]"
  assert "fields [" not in prepare_eql_for_execution(legacy)


def test_eql_prefers_full_output_still_matches_route_tables():
  eql = ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route fields [ipv4-prefix]"
  assert eql_prefers_full_output(eql)

