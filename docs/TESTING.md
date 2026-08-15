# Testing Guide

See also [INSTALL.md](INSTALL.md) and [LLM_CONFIGURATION.md](LLM_CONFIGURATION.md) for setup and chat LLM config.

This document describes the test suite for **eda-mcp-client**, how to run tests, mock patterns, and regression tests for the double-transaction fix.

## Quick Start

```bash
cd ~/Projects/eda-mcp-client
uv sync --native-tls

# Run all tests in tests/
uv run pytest tests/ -v

# Run a single module
uv run pytest tests/test_double_post_fix.py -v

# Run standalone scripts (some modules support __main__)
uv run python tests/test_double_post_fix.py
uv run python tests/test_concurrent_dedup.py
```

Most test modules are **self-contained** and do not require a live EDA cluster or LLM. They use mocks, fakes, and pure function tests.

## Test Layout

```
tests/
├── __init__.py
├── test_concurrent_dedup.py      # Concurrent post dedup + chat fingerprint
├── test_confirm_routing.py       # Workflow confirm routing
├── test_cr_enrichment.py         # VirtualNetwork CR enrichment (mocked MCP)
├── test_double_post_fix.py       # Double-post regression (critical)
├── test_failure_details.py       # Error detail formatting in chat
├── test_query_routing.py         # NL query to tool routing
├── test_revert_routing.py        # Revert/restore routing
├── test_start_workflow.py        # start_workflow command parsing
├── test_transaction_dry_run.py     # dryRun display formatting
├── test_transaction_gateway.py   # Gateway TTL deduplication
├── test_vnet_template.py         # VirtualNetwork template builder
├── test_workflow_catalog.py      # Workflow catalog routing
├── test_workflow_definition.py   # WorkflowDefinition vs MCP prompt routing
└── test_workflow_definitions.py  # Workflow definition list formatting
```

There are also **manual integration scripts** at the project root (not part of the `tests/` suite):

| Script | Purpose | Requires live EDA |
|--------|---------|-------------------|
| `test_chat.py` | Chat agent smoke test | Yes |
| `test_openai.py` | OpenAI provider test | Yes (OpenAI key) |
| `test_fabric_report.py` | Fabric report generation | Yes |

## Test Modules (15 areas)

### 1. `test_double_post_fix.py` — Double-post regression

**Critical regression test.** Verifies that when the MCP SDK raises a structured-content validation error *after* the server has already executed `trans-post-transaction`, only **one** MCP call is made.

```python
class StructuredContentFailClient:
    async def call_tool(self, name, arguments=None):
        self.posts += 1
        raise RuntimeError("structured content validation failed")

    async def call_tool_unvalidated(self, name, arguments=None):
        self.posts += 1
        return result_with_transaction_id
```

**Assertion:** `client.posts == 1` after `post_transaction()`.

Run standalone:

```bash
uv run python tests/test_double_post_fix.py
# prints: double-post regression OK
```

### 2. `test_concurrent_dedup.py` — Concurrent deduplication

Tests two concurrent `post_transaction()` calls with identical args share a single in-flight `asyncio.Task`:

- `SlowClient` sleeps 0.05s per call
- `asyncio.gather(post_transaction(...), post_transaction(...))` → `client.calls == 1`

Also tests `_chat_request_fingerprint()` ignores `request_id` differences.

### 3. `test_transaction_gateway.py` — TTL cache dedup

Tests sequential deduplication within the 60-second TTL:

1. First `post_transaction()` → real MCP call
2. Second identical call → cached result with `_deduplicated: true`
3. `client.calls == 1`

### 4. `test_confirm_routing.py` — Workflow confirm

Verifies that after a dry-run workflow response, the user saying **confirm**:

- `is_workflow_confirm_query("confirm")` → `True`
- `find_pending_workflow_from_messages(prior)` → pending workflow dict
- `resolve_prefetch_calls("confirm", prior)` → `[]` (handled by executor, not prefetch)

### 5. `test_revert_routing.py` — Revert and restore

Tests undo routing after an applied workflow:

- `is_workflow_revert_query("revert"|"undo"|"rollback")`
- `is_workflow_restore_query("restore")`
- `find_applied_workflow_from_messages(prior)` extracts `transaction_id: 123`
- `parse_transaction_undo_command("revert 4087")` → `{"action": "revert", "transaction_id": 4087}`

### 6. `test_query_routing.py` — Natural language routing

| Query | Expected tool |
|-------|--------------|
| `show vnets` | `list_eda_resources` (resource_type=virtualnetwork) |
| `show virtual networks` | same |
| `tell me more about vnet-1` | `get_eda_cr` (name=vnet-1) |
| `details of vnet-1` (with prior list context) | `get_eda_cr` |

Also tests `trans_post_transaction_succeeded()` reads EDA `success`/`state` fields.

### 7. `test_start_workflow.py` — Workflow execution commands

| Command | Routes to |
|---------|-----------|
| `start workflow oam-ping-gvk name=ping1 namespace=eda` | `start_workflow` |
| `start-workflow fabrics-islping ...` | `start_workflow` |
| `run workflow routing-systemping ...` | `start_workflow` |

### 8. `test_workflow_catalog.py` — Catalog routing

| Query | Tool |
|-------|------|
| `run` | `list_eda_workflow_catalog` |
| `list workflows` | `list_eda_workflow_catalog` |
| `list workflow definitions` | `list_eda_resources` (workflowdefinition) |
| `run deploy-fabric ...` | `run_eda_prompt` |
| `workflows` / `workflows help` | `list_eda_workflow_catalog` |

### 9. `test_workflow_definition.py` — Prompt vs workflow def

Distinguishes MCP prompts from WorkflowDefinition CRs:

- `run workflow fabrics-islping ...` → `start_workflow`
- `run create-fabric ...` → `run_eda_prompt` (MCP prompt)
- `run fabrics-islping ...` (unknown name, not in MCP_PROMPT_NAMES) → `start_workflow`

### 10. `test_workflow_definitions.py` — Definition formatting

Tests `workflow_definition_row()`, `format_workflow_definition_list_display()`, and `resolve_workflow_definition_name()` against sample WorkflowDefinition CRs.

### 11. `test_vnet_template.py` — VirtualNetwork template

Comprehensive tests for the service template builder:

- Schema excludes hidden pool fields
- Mandatory name/namespace validation
- L2-only bridge domain CR structure
- L3 requires IRB when BD + router
- Full L3 template with IRB, VLAN, interface selectors
- `template_input_from_args()` infers IRB from bridge_domain + router_id
- `plan_vnet_template_prefetch()` for "create virtual network ..."
- Chat dedup and confirm flow (uses `unittest.mock.patch`)

### 12. `test_cr_enrichment.py` — CR enrichment

Uses a `MockMcp` class that records calls and returns canned EQL/resource responses:

```python
class MockMcp:
    async def __call__(self, tool: str, args: dict):
        self.calls.append((tool, args))
        # return structuredContent based on tool/args
```

Tests `enrich_cr_detail()` merges VNI, EVI, pool, and allocation sections for VirtualNetwork CRs.

Requires `pytest` and `pytest-asyncio` for `@pytest.mark.asyncio`.

### 13. `test_failure_details.py` — Error formatting

Tests rich failure responses in chat:

- `format_error_detail_display()` with `causeIndexedCollection`
- `_annotate_trace_errors()` extracts error from tool trace
- `build_sync_failure_chat_response()` for revert failures
- `build_failure_chat_response()` async with mocked transaction detail

### 14. `test_transaction_dry_run.py` — dryRun display

Tests formatters show `dryRun` in:

- `format_transaction_detail_display()` — markdown and summary text
- `format_tool_display("list_eda_transactions")` — table column
- `format_tool_display("get_eda_transaction_detail")` — detail view

### 15. Gateway + chat dedup integration

Together `test_double_post_fix`, `test_concurrent_dedup`, and `test_transaction_gateway` form the **transaction safety test suite**:

| Scenario | Module | Expected |
|----------|--------|----------|
| SDK validation error after execute | `test_double_post_fix` | 1 MCP call |
| Concurrent identical posts | `test_concurrent_dedup` | 1 MCP call |
| Sequential cache hit | `test_transaction_gateway` | 1 MCP call, `_deduplicated` |
| Chat fingerprint stability | `test_concurrent_dedup` | Same fingerprint regardless of request_id |

## Mock Patterns

### Fake MCP client

The most common pattern for transaction tests:

```python
class FakeClient:
    def __init__(self):
        self.calls = 0

    async def call_tool_unvalidated(self, name, arguments=None):
        self.calls += 1
        class R:
            isError = False
            content = []
            structuredContent = {"transactionId": 42, "success": True, "dryRun": True}
        return R()
```

Always call `clear_transaction_cache()` in setup to reset module-level state:

```python
from eda_mcp_client.web.transaction_gateway import clear_transaction_cache, post_transaction

clear_transaction_cache()
```

### MockMcp for enrichment tests

Callable mock that routes by tool name and EQL substring:

```python
mock = MockMcp({
    ("bridgedomain", "bd-1"): {"kind": "BridgeDomain", ...},
    ("eql", "bd-bd-1"): [{"key": "bd-bd-1", "allocation": "101", ...}],
})
sections = await enrich_cr_detail(vnet_cr, "virtualnetwork", "vnet-1", mock)
```

### Patching workflow executor

For async tests that need to mock transaction detail fetching:

```python
import eda_mcp_client.web.workflow_executor as we
orig = we._transaction_detail_display
we._transaction_detail_display = fake_tx_display
try:
    resp = await build_failure_chat_response(...)
finally:
    we._transaction_detail_display = orig
```

### Prior message fixtures

Routing tests use conversation history fixtures:

```python
prior = [
    {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
    {"role": "assistant", "content": "Dry-run submitted... Reply **confirm** to apply."},
]
```

## Running Tests

### All tests via pytest

```bash
uv run pytest tests/ -v
```

### Individual modules (standalone)

Many modules include `if __name__ == "__main__"` blocks and can run without pytest:

```bash
uv run python tests/test_confirm_routing.py
uv run python tests/test_revert_routing.py
uv run python tests/test_query_routing.py
uv run python tests/test_workflow_catalog.py
uv run python tests/test_workflow_definitions.py
uv run python tests/test_failure_details.py
uv run python tests/test_double_post_fix.py
uv run python tests/test_concurrent_dedup.py
uv run python tests/test_transaction_gateway.py
```

### Async tests

Modules using `@pytest.mark.asyncio` (e.g. `test_cr_enrichment.py`, parts of `test_vnet_template.py`) require:

```bash
uv add --dev pytest pytest-asyncio
uv run pytest tests/test_cr_enrichment.py -v
```

## Regression: Double-Transaction Fix

### Background

A bug caused **duplicate EDA transactions** when:

1. `trans-post-transaction` executed successfully on the server
2. The MCP SDK failed to validate the response `structuredContent`
3. `call_tool()` caught the error and retried, posting again

### Fix

`transaction_gateway.post_transaction()` always calls `call_tool_unvalidated()` (never `call_tool()`). An additional dedup layer uses SHA-256 fingerprints with 60s TTL and in-flight task coalescing.

### Verification checklist

Run these three tests after any change to `transaction_gateway.py`, `chat.py` execute paths, or `workflow_executor.py`:

```bash
uv run python tests/test_double_post_fix.py       # SDK error -> single call
uv run python tests/test_concurrent_dedup.py       # concurrent -> single call
uv run python tests/test_transaction_gateway.py    # sequential -> cached
```

All three must pass. Expected output:

```
double-post regression OK
concurrent dedup tests OK
transaction gateway tests OK
```

### What to watch for

- Any new code path calling `trans-post-transaction` must go through `post_transaction()` or `execute_tool()` (which delegates to the gateway)
- Do not use `client.call_tool("trans-post-transaction", ...)` for writes
- Clear the gateway cache in tests with `clear_transaction_cache()`
- Chat-level dedup in `app.py` is complementary (HTTP request level), not a substitute for gateway dedup

## CI Recommendations

```bash
# Minimal CI script
uv sync --native-tls
uv run python tests/test_double_post_fix.py
uv run python tests/test_concurrent_dedup.py
uv run python tests/test_transaction_gateway.py
uv run python tests/test_confirm_routing.py
uv run python tests/test_revert_routing.py
uv run python tests/test_query_routing.py
uv run python tests/test_workflow_catalog.py
uv run python tests/test_start_workflow.py
uv run python tests/test_workflow_definition.py
uv run python tests/test_workflow_definitions.py
uv run python tests/test_transaction_dry_run.py
uv run python tests/test_failure_details.py
uv run pytest tests/ -v --tb=short
```

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `client.calls == 2` in gateway tests | Call `clear_transaction_cache()` before each test |
| Import errors for web modules | Run from project root with `uv run` |
| `pytest` not found | `uv add --dev pytest pytest-asyncio` |
| Async test hangs | Check for un-awaited coroutines; use `asyncio.run()` in `__main__` blocks |
| Tests pass locally but fail in CI | Ensure no dependency on `.env` or live EDA cluster for unit tests |

## VirtualNetwork templates (UI)

- Templates tab: Namespace is a dropdown (`/api/namespaces`); Bridge domain name (`bd_name`) required on L2 profiles.
- Required fields marked with `*`; hint above Parameters form.
- Unit tests: `pytest tests/test_vnet_template.py` (includes `test_bd_name_required_for_l2_profiles`).
