# EDA MCP Client — Architecture

This document describes the architecture of **eda-mcp-client**: a Python MCP client and web UI for Nokia [Event-Driven Automation (EDA)](https://docs.eda.dev/).

## High-level overview

The project has three layers:

1. **Core MCP client** (`eda_mcp_client/`) — connects to EDA's Streamable HTTP MCP endpoint at `{EDA_HOST}/core/mcp`, handles auth/token refresh, and exposes CLI commands.
2. **Web application** (`eda_mcp_client/web/`) — FastAPI server with a browser UI, chat agent, deterministic query routing, workflow/template executors, and REST API wrappers.
3. **EDA cluster** (external) — MCP tools (`trans-post-transaction`, `list-eda-resources`, `eql`, etc.), REST transaction APIs, and CR data.

```mermaid
flowchart TB
    subgraph UI["Browser UI (static/)"]
        Chat[Chat tab]
        Templates[Templates tab]
        Tools[Tools / Transactions / Prompts / Resources]
    end

    subgraph Web["FastAPI (app.py)"]
        API["/api/* endpoints"]
        ChatEP["/api/chat"]
        Dedup["Chat dedup cache"]
    end

    subgraph Agent["Chat agent (chat.py)"]
        Prefetch["Prefetch routing"]
        LLM["Ollama / OpenAI"]
        Exec["execute_tool()"]
    end

    subgraph Local["Local tool layer"]
        Router["tool_router / query_resolver / prompt_tools"]
        WF["workflow_executor"]
        VNet["vnet_template_executor"]
        GW["transaction_gateway"]
    end

    subgraph MCP["EdaMcpClient"]
        Session["MCP Streamable HTTP session"]
    end

    subgraph EDA["EDA cluster"]
        MCPTools["MCP tools"]
        REST["REST /core/transaction/*"]
    end

    UI --> API
    Chat --> ChatEP
    Templates --> API
    ChatEP --> Dedup
    ChatEP --> Agent
    Prefetch --> Router
    LLM --> Exec
    Exec --> Local
    WF --> GW
    VNet --> GW
    GW --> Session
    Exec --> Session
    Session --> MCPTools
    API --> Session
    WF --> REST
```

## Package layout

| Path | Role |
|------|------|
| `eda_mcp_client/client.py` | `EdaMcpClient` — MCP session, `call_tool`, `call_tool_unvalidated` |
| `eda_mcp_client/auth.py` | Keycloak password grant, token refresh, shared `TokenProvider` |
| `eda_mcp_client/transactions.py` | Transaction list/detail via REST + MCP fallback; revert/restore |
| `eda_mcp_client/cli.py` | `eda-mcp` CLI (`list-tools`, `call-tool`, `list-transactions`, …) |
| `eda_mcp_client/web/app.py` | FastAPI app, REST API, chat endpoint with request deduplication |
| `eda_mcp_client/web/chat.py` | Chat agent: `run_chat`, `execute_tool`, `ChatConfig` |
| `eda_mcp_client/web/prompt_tools.py` | MCP prompt / workflow / vnet prefetch routing |
| `eda_mcp_client/web/query_resolver.py` | List/detail/EQL prefetch planning, disambiguation |
| `eda_mcp_client/web/tool_router.py` | `auto_tool_calls_for_query`, `LOCAL_ONLY_TOOLS` |
| `eda_mcp_client/web/workflow_executor.py` | Fabric create dry-run/apply, confirm/revert flows |
| `eda_mcp_client/web/transaction_gateway.py` | Single deduplicated entry for `trans-post-transaction` |
| `eda_mcp_client/web/service_templates/virtualnetwork_template.py` | VNet CR builder, profiles, validation |
| `eda_mcp_client/web/service_templates/vnet_template_executor.py` | VNet dry-run via transactions |
| `eda_mcp_client/web/cr_catalog.py` | CR type catalog and alias resolution |
| `eda_mcp_client/web/formatters.py` | Markdown tables, transaction/error display |
| `eda_mcp_client/web/static/` | `index.html`, `app.js`, `style.css` |

## MCP and local tools

### EDA MCP tools (remote)

The client discovers tools from the EDA MCP server. Common tools used by this project:

| MCP tool name | Purpose |
|---------------|---------|
| `trans-post-transaction` | Submit create/update/delete transactions (dry-run or apply) |
| `list-eda-resources` | List CRs by group/version/kind |
| `get-eda-resource` | Fetch one CR by kind/name |
| `eql` | Run EQL queries |
| `get-transactions` | Fallback transaction list (EQL view) |
| `trans-get-result-execution-v3` | Transaction execution detail fallback |

Hyphenated names are the raw MCP identifiers. The chat layer exposes **underscore aliases** (e.g. `list_eda_resources`) that map to the correct MCP calls with catalog-derived arguments.

### Local-only tools (`LOCAL_ONLY_TOOLS`)

These are implemented in `execute_tool()` in `chat.py` — they never call MCP by that name directly:

- **Resource queries:** `list_eda_resources`, `get_eda_cr`, `list_eda_toponodes`, `query_eda_view`, `run_eda_eql`
- **Transactions:** `list_eda_transactions`, `get_eda_transaction_detail`
- **Workflows:** `list_eda_workflow_catalog`, `list_eda_prompts`, `run_eda_prompt`, `start_workflow`, `list_eda_workflow_runs`
- **Templates:** `get_vnet_template_schema`, `create_vnet_template`
- **Knowledge:** `read_eda_docs`, `lookup_eda_crd`, `web_search`, `fetch_url`

`transaction_gateway.post_transaction()` is the **only** path that posts to `trans-post-transaction`, using `call_tool_unvalidated` to avoid duplicate posts when MCP output-schema validation fails after the server already executed the transaction.

## Chat agent flow

```mermaid
sequenceDiagram
    participant U as User
    participant API as /api/chat
    participant RC as run_chat
    participant PR as Prefetch routers
    participant EX as execute_tool
    participant GW as transaction_gateway
    participant MCP as EDA MCP

    U->>API: messages + workflow_pending
    API->>API: fingerprint dedup (10s TTL)
    API->>RC: run_chat()

    alt confirm / revert / undo
        RC->>RC: try_apply_workflow_confirm / try_undo_workflow_applied
        RC->>EX: trans-post-transaction (apply)
        EX->>GW: post_transaction
        GW->>MCP: trans-post-transaction
    else prefetch mode (default)
        RC->>PR: resolve_prefetch_calls(query)
        PR-->>RC: tool call plan
        RC->>EX: execute planned tools
        EX->>MCP: list-eda-resources, eql, etc.
    else full agent mode
        RC->>RC: LLM loop (up to CHAT_MAX_TOOL_ROUNDS)
        RC->>EX: model-selected tools
    end

    RC-->>API: reply, tool_trace, workflow_pending
    API-->>U: JSON response
```

### Agent modes (`CHAT_AGENT_MODE`)

| Mode | Behavior |
|------|----------|
| `prefetch` (default) | Deterministic routing for lists, EQL views, docs, prompts, workflows — fast, works with small local models |
| `full` | No prefetch; LLM must choose and iterate over tools (better with capable models) |

### Prefetch routing order (`resolve_prefetch_calls`)

1. Transaction undo commands (`revert 4087`) — handled in `run_chat`, not prefetch
2. **Prompt/workflow/vnet** — `plan_prompt_prefetch` in `prompt_tools.py`
3. **Combine context** — e.g. merge EVI + VNI from prior messages
4. **Detail with context** — `get_eda_cr` using prior list context
5. **Generic list/EQL** — `auto_tool_calls_for_query` in `tool_router.py`

## Create-fabric workflow

Triggered by chat (`run create-fabric fabric_name=X fabric_namespace=Y`) or MCP prompt routing.

```mermaid
sequenceDiagram
    participant U as User
    participant WF as workflow_executor
    participant EX as execute_tool
    participant GW as transaction_gateway
    participant MCP as EDA MCP

    U->>WF: run create-fabric ...
    WF->>EX: list_eda_resources (pools)
    EX->>MCP: list-eda-resources
    WF->>WF: build_fabric_cr()
    WF->>EX: trans-post-transaction (dryRun=true)
    EX->>GW: post_transaction
    GW->>MCP: trans-post-transaction
    WF-->>U: summary + workflow_pending.tx_args

    U->>WF: confirm
    WF->>EX: trans-post-transaction (dryRun=false, same crs)
    EX->>GW: post_transaction
    GW->>MCP: trans-post-transaction
    WF-->>U: applied + transaction_id + workflow_applied
```

Key functions:

- `dry_run_create_fabric()` — discovers IP/subnet/index pools, builds Fabric CR, posts dry-run
- `apply_workflow_confirm()` / `apply_pending_fabric_workflow()` — sets `dryRun=false` on stored `tx_args`
- `try_apply_workflow_confirm()` — chat entry for **confirm** / **yes** / **apply**

## VirtualNetwork template flow

Profiles: `l2-only`, `l2-irb`, `l3-routed-only` (see `virtualnetwork_template.py`).

```mermaid
sequenceDiagram
    participant UI as Templates tab / Chat
    participant VT as virtualnetwork_template
    participant VE as vnet_template_executor
    participant GW as transaction_gateway
    participant MCP as EDA MCP

    UI->>VT: template_schema / build_virtualnetwork_cr
    UI->>VE: dry_run_vnet_template
    VE->>GW: post_transaction (dryRun=true)
    GW->>MCP: trans-post-transaction
    VE-->>UI: workflow_pending (prompt=vnet-template)

    UI->>VE: confirm (via apply_workflow_confirm)
    VE->>GW: post_transaction (dryRun=false)
    GW->>MCP: trans-post-transaction
```

REST endpoints (also used by Templates tab):

- `GET /api/templates/virtualnetwork` — schema
- `POST /api/templates/virtualnetwork/preview` — build CR without posting
- `POST /api/templates/virtualnetwork/dry-run` — dry-run transaction
- `POST /api/templates/virtualnetwork/confirm` — apply pending `workflow_pending`

## Query routing

```mermaid
flowchart TD
    Q[User query] --> N{normalize_run_query}
    N --> P{plan_prompt_prefetch}
    P -->|match| PT[run_eda_prompt / start_workflow / create_vnet_template]
    P -->|no| C{plan_combine_from_context}
    C -->|match| EQL1[query_eda_view]
    C -->|no| D{plan_detail_with_context}
    D -->|match| GET[get_eda_cr]
    D -->|no| A{auto_tool_calls_for_query}
    A --> L[list_eda_resources]
    A --> V[query_eda_view]
    A --> K[read_eda_docs / lookup_eda_crd]
    A --> T[list_eda_transactions]
    A --> S[_suggestions ambiguous]
```

Examples:

- `show vnets` → `list_eda_resources(resource_type=virtualnetwork)`
- `details of vnet-1` (after a list) → `get_eda_cr(resource_type=virtualnetwork, name=vnet-1)`
- `show evi and vni for bd-1` → `query_eda_view` with composed EQL
- `list workflows` → `list_eda_workflow_catalog`

## REST API endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Web UI (`index.html`) |
| GET | `/api/status` | MCP connection status |
| GET | `/api/tools` | List MCP tools |
| POST | `/api/tools/call` | Call any MCP tool |
| GET | `/api/transactions` | Full transaction log (REST preferred) |
| GET | `/api/transactions/{id}` | Execution detail |
| GET | `/api/transactions/{id}/summary` | Summary row |
| POST | `/api/transactions/{id}/revert` | Revert transaction |
| POST | `/api/transactions/{id}/restore` | Restore to transaction |
| GET | `/api/resources` | MCP resources + templates |
| POST | `/api/resources/read` | Read resource URI |
| GET | `/api/workflows` | MCP prompts + WorkflowDefinition CRs |
| GET | `/api/prompts` | List prompts |
| POST | `/api/prompts/get` | Render prompt |
| GET | `/api/templates/virtualnetwork` | VNet template schema |
| POST | `/api/templates/virtualnetwork/preview` | Preview CR |
| POST | `/api/templates/virtualnetwork/dry-run` | Dry-run apply |
| POST | `/api/templates/virtualnetwork/confirm` | Confirm apply |
| GET | `/api/chat/status` | Chat/LLM configuration |
| POST | `/api/chat` | Chat agent (with dedup) |

## UI flows

### Chat tab

- Sends `POST /api/chat` with message history and optional `workflow_pending` / `workflow_applied`
- Renders markdown replies, formatted tables, tool traces, transaction details
- **Confirm** after dry-run applies pending transaction; **revert** / **restore** undo applied workflows
- Duplicate requests within 10s (same fingerprint, ignoring `request_id`) return cached response

### Templates tab

- Loads VirtualNetwork schema from `/api/templates/virtualnetwork`
- Profile-driven form (L2 only, L2+IRB, L3 routed)
- **Preview** → **Dry run** → **Confirm** chain mirrors chat workflow state

### Other tabs

- **Transactions** — full log via REST, revert/restore actions
- **Tools** — browse and invoke raw MCP tools with JSON arguments
- **Prompts** — list and render MCP prompts
- **Resources** — browse and read MCP resources

## Configuration (environment variables)

### EDA connection

| Variable | Description |
|----------|-------------|
| `EDA_HOST` | EDA API/UI base URL (e.g. `https://localhost:9443`) |
| `EDA_VERIFY_SSL` | TLS verification (`false` for local dev) |
| `EDA_TOKEN` | Short-lived bearer token (optional) |
| `EDA_REFRESH_TOKEN` | Refresh token seed (optional) |
| `EDA_MCP_CLIENT_ID` | Keycloak client ID for password grant |
| `EDA_MCP_CLIENT_SECRET` | Keycloak client secret |
| `EDA_MCP_USER` / `EDA_MCP_PASS` | Service account credentials |
| `EDA_TOKEN_REFRESH_BUFFER_SECONDS` | Refresh before expiry (default 60) |

### Chat / LLM

| Variable | Description |
|----------|-------------|
| `CHAT_PROVIDER` | `ollama` (default) or `openai` |
| `CHAT_API_BASE` | LLM API base URL |
| `CHAT_API_KEY` | API key (`ollama` for local) |
| `CHAT_MODEL` | Model name |
| `CHAT_AGENT_MODE` | `prefetch` or `full` |
| `CHAT_ENABLE_WEB` | Enable web_search / fetch_url tools |
| `CHAT_VERIFY_SSL` | SSL for external fetches |
| `CHAT_MAX_TOOL_ROUNDS` | Max LLM tool iterations (default 12) |

Copy `.env.example` to `.env` and adjust for your cluster.

## Deduplication and safety

Two dedup layers prevent duplicate EDA transactions:

1. **`transaction_gateway`** — 60s TTL cache + in-flight coalescing per normalized `tx_args` fingerprint; uses `call_tool_unvalidated` only
2. **`/api/chat`** — 10s TTL cache + in-flight coalescing per message/workflow fingerprint (ignores `request_id`)

See [TESTING.md](TESTING.md) for regression tests (`test_double_post_fix`, `test_concurrent_dedup`).

## Running the web UI

```bash
cd ~/Projects/eda-mcp-client
uv sync --native-tls
cp .env.example .env   # edit credentials
uv run eda-mcp-web
```

Open http://127.0.0.1:8080
