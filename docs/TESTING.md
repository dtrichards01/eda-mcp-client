# EDA MCP Client — Testing Guide

This document describes the test suite in `tests/`, common patterns, and how to run tests.

## Quick start

From the project root:

```bash
cd ~/Projects/eda-mcp-client
export PYTHONPATH=.

# Run a single test file (many include a __main__ runner)
.venv/bin/python3 tests/test_query_routing.py

# Run all script-style tests
for f in tests/test_*.py; do
  echo "==> $f"
  .venv/bin/python3 "$f" || exit 1
done
```

For async tests and files using `@pytest.mark.asyncio`, install pytest in the venv and run:

```bash
# If pip is available in the venv:
.venv/bin/python3 -m pip install pytest pytest-asyncio
PYTHONPATH=. .venv/bin/python3 -m pytest tests/ -v
```

> **Note:** `pytest` is not a core project dependency. Most tests are runnable as plain scripts; two files (`test_cr_enrichment.py`, `test_failure_details.py`) expect pytest.

## Test run status (verified)

As of the documentation commit, running script-style tests (`PYTHONPATH=. .venv/bin/python3 tests/test_<name>.py`) passes:

| File | Result |
|------|--------|
| `test_concurrent_dedup.py` | Pass |
| `test_double_post_fix.py` | Pass |
| `test_transaction_gateway.py` | Pass |
| `test_query_routing.py` | Pass |
| `test_confirm_routing.py` | Pass |
| `test_revert_routing.py` | Pass |
| `test_start_workflow.py` | Pass |
| `test_workflow_catalog.py` | Pass |
| `test_workflow_definition.py` | Pass |
| `test_workflow_definitions.py` | Pass |
| `test_vnet_template.py` | Pass |
| `test_transaction_dry_run.py` | Defines tests only — run with pytest |
| `test_cr_enrichment.py` | Requires pytest + pytest-asyncio |
| `test_failure_details.py` | Requires pytest (one assertion may need update if executor trace shape changed) |

## Test file reference

### `test_concurrent_dedup.py`

**Purpose:** Regression tests for duplicate request / transaction coalescing.

| Test | What it verifies |
|------|------------------|
| `test_concurrent_post_transaction_dedup` | Two concurrent `post_transaction()` calls with identical args produce **one** MCP call; second result has `_deduplicated` |
| `test_chat_fingerprint_ignores_request_id` | Chat dedup fingerprint is stable across different `request_id` values |

**Patterns:** `asyncio`, `FakeTxClient` mock, `clear_transaction_cache()` in setup.

### `test_double_post_fix.py`

**Purpose:** Regression for [double transaction post bug](transaction_gateway).

Verifies that when `call_tool` raises on structured-content validation **after** the server executed, `post_transaction` uses `call_tool_unvalidated` and performs exactly **one** post.

```python
class StructuredContentFailClient:
    async def call_tool(self, ...):
        raise RuntimeError("structured content validation failed")
    async def call_tool_unvalidated(self, ...):
        self.posts += 1
        return R()  # success payload
```

### `test_transaction_gateway.py`

**Purpose:** Sequential duplicate `post_transaction` calls are deduplicated within TTL.

### `test_query_routing.py`

**Purpose:** List vs detail routing for VirtualNetwork queries.

Covers:

- `show vnets` / `show virtual networks` → `list_eda_resources(virtualnetwork)` not `get_eda_cr`
- `tell me more about vnet-1` → `get_eda_cr`
- Context follow-up `details of vnet-1` after a list message
- `trans_post_transaction_succeeded()` dry-run success detection

### `test_confirm_routing.py`

**Purpose:** After a fabric dry-run, `confirm` must not be mis-routed to `get_eda_cr`.

Asserts `resolve_prefetch_calls("confirm", prior)` returns `[]` and `plan_detail_with_context` returns `None`.

### `test_revert_routing.py`

**Purpose:** Revert/restore routing and transaction ID parsing.

- `revert`, `undo`, `rollback` recognized as revert queries
- `restore` recognized as restore
- `parse_transaction_undo_command("revert 4087")` → `{action, transaction_id}`
- Bare `revert` with applied workflow context does not prefetch list/detail tools

### `test_start_workflow.py`

**Purpose:** `start-workflow` / `start workflow` chat commands route to `start_workflow` tool with parsed name/namespace args.

### `test_workflow_catalog.py`

**Purpose:** Workflow catalog prefetch routing.

- `run`, `list workflows`, `workflows help` → `list_eda_workflow_catalog`
- `list workflow definitions` → `list_eda_resources(workflowdefinition)`
- `run deploy-fabric ...` → `run_eda_prompt`

### `test_workflow_definition.py`

**Purpose:** Distinguish MCP prompts (`create-fabric`) from WorkflowDefinition execution (`start_workflow`).

### `test_workflow_definitions.py`

**Purpose:** WorkflowDefinition list formatting and name resolution by Kind (e.g. `Ping` → `oam-ping-gvk`).

### `test_transaction_dry_run.py`

**Purpose:** Transaction detail formatters show `dryRun` flag correctly in markdown and tables.

Uses plain `def test_*` functions — run with pytest.

### `test_vnet_template.py`

**Purpose:** VirtualNetwork template validation, CR building, prefetch, confirm flow.

Notable tests:

- Profile schemas exclude user-editable pool fields (fixed pools)
- `l2-only`, `l2-irb`, `l3-routed-only` CR structure
- `plan_vnet_template_prefetch` for natural language commands
- Confirm without `tx_args` must not apply fabric workflow
- Confirm with `tx_args` applies once
- Dry-run success detection without `transactionId`

### `test_cr_enrichment.py`

**Purpose:** `enrich_cr_detail()` merges VNI, EVI, pools, and allocations for VirtualNetwork detail views.

**Patterns:** `pytest`, `@pytest.mark.asyncio`, `MockMcp` with canned EQL/list responses.

### `test_failure_details.py`

**Purpose:** Rich error display for failed transactions and workflow steps.

Covers `format_error_detail_display`, trace annotation helpers, `build_sync_failure_chat_response`, and async `build_failure_chat_response`.

## Common test patterns

### 1. Script-style tests (no pytest)

Many files use module-level assertions or a `if __name__ == "__main__"` block:

```python
assert plan_detail_query("show vnets") is None
print("query routing tests OK")
```

Run directly: `PYTHONPATH=. .venv/bin/python3 tests/test_query_routing.py`

### 2. Async tests

```python
async def test_concurrent_post_transaction_dedup():
    clear_transaction_cache()
    ...
    r1, r2 = await asyncio.gather(post_transaction(c, args), post_transaction(c, args))
```

Wrapped in `asyncio.run(_run())` at the bottom of the file.

### 3. Mock MCP clients

Fake clients implement `call_tool` / `call_tool_unvalidated` with counters to assert call counts:

```python
class FakeTxClient:
    def __init__(self):
        self.calls = 0
    async def call_tool_unvalidated(self, name, arguments=None):
        self.calls += 1
        return R()
```

### 4. Conversation context fixtures

Routing tests build `prior` message lists simulating chat history:

```python
prior = [
    {"role": "user", "content": "show vnets"},
    {"role": "assistant", "content": "**Virtual Networks** — 2\n\nNames: vnet-1, vnet-2"},
]
calls = resolve_prefetch_calls("details of vnet-1", prior + [...])
```

### 5. Pure function tests

Template and formatter tests call builders/validators with no I/O:

```python
cr = build_virtualnetwork_cr(inp)
errors = validate_vnet_template(inp)
```

## Regression tests (important)

| Concern | Test file | Key assertion |
|---------|-----------|---------------|
| Double `trans-post-transaction` on schema validation error | `test_double_post_fix.py` | `client.posts == 1` |
| Concurrent duplicate posts | `test_concurrent_dedup.py` | `c.calls == 1`, `_deduplicated` set |
| Sequential duplicate posts (gateway TTL) | `test_transaction_gateway.py` | `c.calls == 1` |
| Chat request dedup fingerprint | `test_concurrent_dedup.py` | Same fingerprint regardless of `request_id` |
| Confirm not routed to get_eda_cr | `test_confirm_routing.py` | `resolve_prefetch_calls("confirm", prior) == []` |
| VNet confirm requires tx_args | `test_vnet_template.py` | `test_confirm_vnet_without_tx_args_does_not_apply_fabric` |

## Root-level ad-hoc tests

These live outside `tests/` and are manual/dev scripts, not part of the standard suite:

- `test_chat.py` — interactive chat smoke test
- `test_fabric_report.py` — fabric reporting experiment
- `test_openai.py` — OpenAI provider smoke test

## CI recommendation

Add `pytest` and `pytest-asyncio` as optional dev dependencies, then:

```bash
PYTHONPATH=. pytest tests/ -v --tb=short
```

Until then, the `for f in tests/test_*.py` loop plus pytest for async files is sufficient for local verification.

## Related documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — system design, flows, and API reference
- [README.md](../README.md) — setup and usage
