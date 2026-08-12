from eda_mcp_client.web.nokia_docs import is_nokia_docs_query, load_index, resolve_chapter, search_nokia_docs

def test_index_loaded():
    assert len(load_index().get("chapters") or []) >= 50

def test_search_evpn():
    hits = search_nokia_docs("srl evpn vxlan", limit=5)
    assert hits

def test_search_sros_qos():
    hits = search_nokia_docs("sros qos", platform="sros", limit=5)
    assert hits

def test_is_nokia_docs_query():
    assert is_nokia_docs_query("how does SR Linux configure EVPN")
    assert not is_nokia_docs_query("show allocations")

def test_resolve_book():
    ch = resolve_chapter("vpn-services")
    assert ch
