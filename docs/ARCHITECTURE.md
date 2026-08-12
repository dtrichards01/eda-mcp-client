# Architecture

This document describes the system design of **eda-mcp-client** — a Python MCP client and web UI for Nokia Event-Driven Automation (EDA).
For a narrative overview of current behavior (tools, LLM, tuning), see [TECH_NOTE.md](./TECH_NOTE.md).


## Overview

eda-mcp-client connects to the EDA cluster's built-in MCP server over **Streamable HTTP** at `{EDA_HOST}/core/mcp`. It provides:

- A **CLI** (`eda-mcp`) for listing and invoking MCP tools, resources, and prompts
- A **library** (`EdaMcpClient`) for programmatic access
- A **FastAPI web UI** (`eda-mcp-web`) with tool explorer, transaction log, chat agent, and workflow/template execution

```mermaid
flowchart TB
    subgraph clients [Client Layer]
        CLI[eda-mcp CLI]
        WEB[eda-mcp-web FastAPI]
        LIB[EdaMcpClient library]
    end

    subgraph core [Core Package]
        AUTH[auth.py TokenProvider]
        CLIENT[client.py MCP session]
        TXN[transactions.py REST plus MCP fallback]
    end

    subgraph web [Web Layer]
        CHAT[chat.py LLM agent]
        ROUTER[tool_router.py query_resolver.py]
        WF[workflow_executor.py]
        GW[transaction_gateway.py]
        TMPL[service_templates/]
        FMT[formatters.py]
    end

    subgraph external [External Services]
        EDA_MCP[EDA MCP Server /core/mcp]
        EDA_REST[EDA Core REST API]
        KC[Keycloak token endpoint]
        LLM[Ollama / OpenAI]
    end

    CLI --> CLIENT
    LIB --> CLIENT
    WEB --> CLIENT
    WEB --> TXN
    WEB --> CHAT
    CHAT --> ROUTER
    CHAT --> WF
    CHAT --> GW
    CHAT --> TMPL
    CHAT --> FMT
    CLIENT --> AUTH
    CLIENT --> EDA_MCP
    TXN --> EDA_REST
    TXN --> EDA_MCP
    AUTH --> KC
    CHAT --> LLM
    GW --> EDA_MCP
```

## Package Layout

```
eda_mcp_client/
├── __init__.py          # Public exports (EdaMcpClient)
├── auth.py              # Keycloak token acquisition and auto-refresh
├── client.py            # MCP Streamable HTTP session wrapper
├── cli.py               # argparse CLI entry point
├── transactions.py      # Transaction list/detail/revert/restore helpers
└── web/
    ├── app.py           # FastAPI routes and static UI
    ├── chat.py          # LLM chat agent with tool execution
    ├── session.py       # Short-lived MCP connection helper
    ├── auth_session.py  # Human Keycloak login and sessions
    ├── request_context.py  # Per-request FastAPI context
    ├── field_policy.py  # Template field-level RBAC
    ├── field_policies.yaml  # Default field edit policies
    ├── tool_router.py   # Tool name normalization and auto-routing
    ├── query_resolver.py# Natural-language query to prefetch plans
    ├── workflow_executor.py  # Deterministic workflow execution
    ├── transaction_gateway.py  # Deduplicated trans-post-transaction
    ├── transaction_args.py   # Transaction argument normalization
    ├── formatters.py    # Markdown/table display formatters
    ├── cr_catalog.py    # CR type catalog and routing guide
    ├── cr_enrichment.py # VirtualNetwork detail enrichment
    ├── prompt_tools.py  # MCP prompt and workflow prefetch
    ├── prompt_workflow.py
    ├── workflow_definitions.py
    ├── workflow_definition_executor.py
    ├── eql_views.py / eql_filters.py / eql_compose.py
    ├── eda_docs.py / eda_crd.py / knowledge_router.py
    ├── service_templates/
    │   ├── virtualnetwork_template.py
    │   └── vnet_template_executor.py
    └── static/          # index.html, app.js, style.css
```

## Authentication

Authentication is handled by `TokenProvider` in `auth.py`. Credentials load from environment variables (via `.env`).

```mermaid
sequenceDiagram
    participant App as Client / Web UI
    participant TP as TokenProvider
    participant KC as Keycloak
    participant EDA as EDA MCP / REST

    App->>TP: get_access_token()
    alt JWT still valid with buffer
        TP-->>App: cached access_token
    else refresh_token available
        TP->>KC: grant_type=refresh_token
        KC-->>TP: new access_token + refresh_token
        TP-->>App: access_token
    else password grant configured
        TP->>KC: grant_type=password
        KC-->>TP: access_token + refresh_token
        TP-->>App: access_token
    else static EDA_TOKEN
        TP-->>App: EDA_TOKEN warn if expired
    end
    App->>EDA: Authorization Bearer token
```

| Variable | Purpose |
|----------|---------|
| `EDA_HOST` | EDA API ingress URL |
| `EDA_VERIFY_SSL` | TLS verification (default `false` for local dev) |
| `EDA_TOKEN` | Pre-issued bearer token (short-lived, no auto-refresh) |
| `EDA_REFRESH_TOKEN` | Optional seed refresh token |
| `EDA_MCP_CLIENT_ID` / `EDA_MCP_CLIENT_SECRET` | Keycloak client credentials |
| `EDA_MCP_USER` / `EDA_MCP_PASS` | Password grant (recommended for automation) |
| `EDA_TOKEN_REFRESH_BUFFER_SECONDS` | Refresh before expiry (default 60s) |

`EdaMcpClient` uses a **shared** `TokenProvider` by default so dry-run and confirm operations reuse refreshed credentials.

## MCP Client (`client.py`)

`EdaMcpClient` wraps the official MCP Python SDK's `streamable_http_client`:

1. Creates an `httpx.AsyncClient` with `BearerAuth` (auto-refreshes on each request)
2. Opens a `ClientSession` and calls `initialize()`
3. Exposes `list_tools`, `list_resources`, `call_tool`, `read_resource`, `get_prompt`

**Structured content workaround:** Some EDA tools return results without valid `structuredContent` schemas. `call_tool` catches SDK validation errors and retries via `call_tool_unvalidated` (raw `send_request`). **Important:** `transaction_gateway.py` always uses `call_tool_unvalidated` for `trans-post-transaction` to avoid double-posting when validation fails after the server has already executed.

## Transaction Layer (`transactions.py`)

Transaction operations prefer the EDA Core REST API with MCP tool fallback:

| Operation | Primary path | Fallback |
|-----------|-------------|----------|
| List | `GET /core/transaction/v2/result/summary` | MCP `get-transactions` |
| Detail | `GET /core/transaction/v3/result/execution/{id}` | MCP `trans-get-result-execution-v3` |
| Revert | `POST /core/transaction/v2/revert/{id}` | MCP `trans-revert-transaction` |
| Restore | `POST /core/transaction/v2/restore/{id}` | MCP `trans-restore-transaction` |

`wait_for_transaction_summary()` polls the transaction list until a row reaches a terminal state.

## Transaction Gateway (`transaction_gateway.py`)

All write paths (workflows, templates, chat agent) must post transactions through `post_transaction()`:

```mermaid
flowchart TD
    A[post_transaction args] --> B[Normalize + fingerprint SHA-256]
    B --> C{Cache hit within 60s TTL?}
    C -->|yes| D[Return cached result + _deduplicated]
    C -->|no| E{In-flight task for fingerprint?}
    E -->|yes| F[Await existing asyncio.Task]
    E -->|no| G[Create task call_tool_unvalidated trans-post-transaction]
    G --> H[Cache result]
    F --> I[Return result]
    H --> I
```

This prevents duplicate EDA transactions from:

- Concurrent identical requests (race condition)
- MCP SDK structured-content validation retries after server execution
- Chat request deduplication at the HTTP layer (`app.py`)

## Web UI (`web/app.py`)

FastAPI serves a single-page app from `static/` and exposes REST endpoints:

### Status and MCP

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Static UI (`index.html`) |
| `GET` | `/api/status` | Connection health, host, tool count |
| `GET` | `/api/tools` | List MCP tools |
| `POST` | `/api/tools/call` | Invoke an MCP tool |
| `GET` | `/api/resources` | List resources and templates |
| `POST` | `/api/resources/read` | Read a resource URI |

### Transactions

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/transactions` | Full transaction log |
| `GET` | `/api/transactions/{id}` | Execution detail |
| `GET` | `/api/transactions/{id}/summary` | Summary row from list |
| `POST` | `/api/transactions/{id}/revert` | Revert committed transaction |
| `POST` | `/api/transactions/{id}/restore` | Restore cluster to past state |

### Templates, Workflows, Prompts

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/templates/virtualnetwork` | VNet template JSON schema |
| `POST` | `/api/templates/virtualnetwork/preview` | Build CR without posting |
| `POST` | `/api/templates/virtualnetwork/dry-run` | Post with `dryRun=true` |
| `POST` | `/api/templates/virtualnetwork/confirm` | Apply pending dry-run |
| `GET` | `/api/workflows` | Workflow definitions and runs |
| `GET` | `/api/prompts` | MCP prompt catalog |
| `POST` | `/api/prompts/get` | Render a prompt |

### Chat

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/chat/status` | LLM provider, model, agent mode |
| `POST` | `/api/chat` | Run chat turn with tool execution |

Each API handler uses `with_client()` from `session.py` — a short-lived MCP connection per request.

## Chat Agent (`chat.py`)

The chat agent combines an LLM (Ollama or OpenAI) with deterministic prefetch routing and MCP tool execution.

```mermaid
flowchart TD
    U[User message] --> P{Agent mode}
    P -->|prefetch default| Q[query_resolver + tool_router]
    P -->|full| L[LLM decides tools]
    Q --> R{Special handlers}
    R -->|confirm| C[apply_workflow_confirm]
    R -->|revert/restore| V[undo_transaction_by_id]
    R -->|vnet template| T[vnet_template_executor]
    R -->|workflow run| W[try_deterministic_workflow]
    R -->|normal query| F[Prefetch tool calls]
    F --> E[execute_tool via transaction_gateway]
    L --> E
    E --> FMT[formatters to markdown reply]
    C --> E
    W --> E
    T --> E
```

### Agent modes

| `CHAT_AGENT_MODE` | Behavior |
|-------------------|----------|
| `prefetch` (default) | Deterministic routing for lists, EQL, docs, workflows — fast, works with small Ollama models |
| `full` | LLM selects all tools; use with capable models (`qwen3`, `qwen2.5`, GPT-4) |

### Local tools vs MCP tools

The chat layer defines **local tools** (implemented in Python, not forwarded to MCP):

- `list_eda_resources`, `get_eda_cr`, `list_eda_toponodes`
- `query_eda_view`, `run_eda_eql`
- `list_eda_transactions`, `get_eda_transaction_detail`
- `list_eda_workflow_catalog`, `list_eda_workflow_runs`, `start_workflow`
- `run_eda_prompt`, `read_eda_docs`, `lookup_eda_crd`
- `create_vnet_template`

`tool_router.py` normalizes LLM-emitted tool names (hyphens vs underscores, aliases) before execution.

### Workflow lifecycle

```mermaid
stateDiagram-v2
    [*] --> DryRun: run create-fabric
    DryRun --> Pending: dryRun=true success
    Pending --> Applied: user says confirm
    Pending --> DryRun: user adjusts args
    Applied --> Reverted: user says revert
    Applied --> [*]
    Reverted --> [*]
```

1. User runs a workflow prompt (e.g. `run create-fabric fabric_name=test`)
2. Executor posts `trans-post-transaction` with `dryRun=true`
3. Assistant prompts user to reply **confirm** to apply
4. `try_apply_workflow_confirm` posts with `dryRun=false`
5. User can **revert** or **restore** by transaction ID

## Query Resolution (`query_resolver.py`)

Natural-language queries are parsed into **prefetch plans** before the LLM runs:

- **List queries** — "show vnets", "list interfaces" → `list_eda_resources` with resolved CR type
- **Detail queries** — "tell me about vnet-1" → `get_eda_cr`
- **Context queries** — "details of vnet-1" after a list → resolves name from prior assistant message
- **Protocol-qualified interfaces** — "ospf interface state" → correct CR key (`ospfinterfacestate`)
- **Ambiguous queries** — returns suggestions instead of guessing

`cr_catalog.py` maintains the CR type registry with EQL paths and routing guide rows.

## Service Templates

`service_templates/virtualnetwork_template.py` builds `VirtualNetwork` CRs from a structured input form:

- Profiles: L2-only, L3 with IRB, full stack
- Hidden pool defaults (`evi-pool`, `vni-pool`, `tunnel-index-pool`)
- Validation rules (name required, L3 needs IRB when BD + router)
- Annotation `eda.nokia.com/template: virtualnetwork`

`vnet_template_executor.py` integrates with the chat prefetch path (`plan_vnet_template_prefetch`).

## Configuration Reference

### EDA connection

See `.env.example` for all variables. Key settings:

- `EDA_HOST`, `EDA_VERIFY_SSL`
- Keycloak password grant or `EDA_TOKEN`

### Chat / LLM

| Variable | Default | Description |
|----------|---------|-------------|
| `CHAT_PROVIDER` | `ollama` | `ollama` or `openai` |
| `CHAT_API_BASE` | `http://127.0.0.1:11434/v1` | LLM API base URL |
| `CHAT_API_KEY` | `ollama` | API key (required for OpenAI) |
| `CHAT_MODEL` | `qwen3:8b` | Model name |
| `CHAT_ENABLE_WEB` | `true` | Allow web search tools |
| `CHAT_VERIFY_SSL` | `true` | TLS for LLM API |
| `CHAT_MAX_TOOL_ROUNDS` | `12` | Max tool-call iterations |
| `CHAT_AGENT_MODE` | `prefetch` | `prefetch` or `full` |

## CLI Entry Points

| Command | Module | Description |
|---------|--------|-------------|
| `eda-mcp` | `cli.py` | CLI for MCP operations |
| `eda-mcp-web` | `web/app.py` | FastAPI web server |

## Dependencies

| Package | Role |
|---------|------|
| `mcp` | MCP SDK (Streamable HTTP client) |
| `httpx` | HTTP client for REST and auth |
| `fastapi` / `uvicorn` | Web UI |
| `python-dotenv` | `.env` loading |
| `markdownify` | HTML to markdown for docs fetch |

## Design Principles

1. **REST first, MCP fallback** — Transaction operations prefer Core REST APIs for parity with the EDA UI
2. **Single post gateway** — All `trans-post-transaction` calls go through `transaction_gateway.post_transaction()`
3. **Unvalidated MCP for writes** — Avoid SDK retry that creates duplicate transactions
4. **Prefetch for reliability** — Deterministic routing reduces LLM hallucination of tool names
5. **Short-lived sessions** — Each web request opens its own MCP connection via `with_client()`

## Authentication and RBAC

See **[RBAC.md](RBAC.md)** for the full design (human login, EDA RBAC, template field policies).

### Web auth components (added)

```
eda_mcp_client/web/
├── auth_session.py      # Keycloak OAuth, sessions, token refresh
├── request_context.py   # Per-request context for with_client()
├── field_policy.py      # Template field-level RBAC engine
├── field_policies.yaml  # Default group → editable fields policy
└── session.py           # Resolves per-user TokenProvider
```

When `EDA_WEB_AUTH=true`, the web layer sits in front of MCP calls:

```mermaid
flowchart LR
    Browser -->|cookie| Web[FastAPI]
    Web --> AuthMW[auth middleware]
    AuthMW --> Session[auth_session]
    Session --> TP[TokenProvider per user]
    TP --> MCP[EdaMcpClient]
    MCP --> EDA[EDA /core/mcp]
    Web --> FP[field_policy]
    FP --> TMPL[VirtualNetwork template]
```

Template writes pass through `field_policy.enforce_writable_args()` before dry-run/confirm.

