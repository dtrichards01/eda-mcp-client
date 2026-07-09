from eda_mcp_client.web.tool_results import normalize_structured_content, rows_from_tool_result
from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace


def test_rows_from_list_structured_content():
    rows = [{"name": "n1", "kind": "TopoNode"}, {"name": "n2", "kind": "TopoNode"}]
    result = {"structuredContent": rows}
    assert len(rows_from_tool_result(result)) == 2


def test_rows_from_content_json():
    import json

    data = [{"name": "n1"}]
    result = {
        "structuredContent": None,
        "content": [{"type": "text", "text": json.dumps({"data": data})}],
    }
    assert rows_from_tool_result(result) == data


def test_normalize_list_to_data_wrapper():
    rows = [{"name": "ns1"}]
    assert normalize_structured_content(rows) == {"data": rows}


def test_scope_eql_namespace_appends_where():
    eql = ".namespace.resources.cr.core_eda_nokia_com.v1.toponode"
    scoped = scope_eql_to_namespace(eql, "eda")
    assert scoped.endswith('where (.namespace.name = "eda")')


def test_scope_eql_namespace_extends_existing_where():
    eql = '.namespace.alarms.v1.alarm where (cleared = "false")'
    scoped = scope_eql_to_namespace(eql, "eda")
    assert '(.namespace.name = "eda") AND cleared = "false"' in scoped