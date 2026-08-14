# EDA MCP Client — Technical Note (current behavior)

This note describes how **eda-mcp-client** works in the lab setup: architecture, security (RBAC), tools, chat agent, LLM configuration, and tuning.

Extended reference: [ARCHITECTURE.md](./ARCHITECTURE.md) (full API tables), [RBAC.md](./RBAC.md) (operational Keycloak setup), [TESTING.md](./TESTING.md).

---

## 1. What this client is

**eda-mcp-client** is a Python application that talks to Nokia EDA’s built-in MCP server and wraps it with:

| Surface | Entry | Role |
|---------|--------|------|
| **CLI** | `eda-mcp` (`cli.py`) | Discover and call MCP tools, resources, and prompts from the shell |
| **Library** | `EdaMcpClient` (`client.py`) | Programmatic MCP + auth for scripts and tests |
| **Web UI** | `eda-mcp-web` / `./scripts/start-web.sh` (`web/app.py`) | Browser UI: tool explorer, transactions, templates, **chat agent** |

All cluster operations ultimately go to EDA at:

- **MCP:** `{EDA_HOST}/core/mcp` (Streamable HTTP, MCP Python SDK)
- **REST:** EDA Core APIs (transactions, etc.) via `transactions.py` with MCP fallback

---

## 2. Architecture

### Overview

eda-mcp-client connects to the EDA cluster’s built-in MCP server over **Streamable HTTP** at `{EDA_HOST}/core/mcp`.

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

### Package layout

```
eda_mcp_client/
├── auth.py              # Keycloak token acquisition and auto-refresh
├── client.py            # MCP Streamable HTTP session wrapper
├── cli.py               # CLI entry point
├── transactions.py      # Transaction list/detail/revert/restore
└── web/
    ├── app.py           # FastAPI routes and static UI
    ├── chat.py          # LLM chat agent with tool execution
    ├── session.py       # Short-lived MCP connection + tool list cache
    ├── auth_session.py  # Human Keycloak login and sessions
    ├── request_context.py
    ├── field_policy.py / field_policies.yaml
    ├── tool_router.py / query_resolver.py
    ├── workflow_executor.py / transaction_gateway.py
    ├── cr_catalog.py / formatters.py / eql_views.py …
    └── service_templates/   # VirtualNetwork template + executor
```

### MCP client (`client.py`)

`EdaMcpClient` uses the MCP SDK `streamable_http_client`, `initialize()`, then `list_tools`, `call_tool`, `read_resource`, `get_prompt`. Some EDA tools omit valid structured content; `call_tool` retries via `call_tool_unvalidated` on validation errors.

### Transaction layer (`transactions.py`)

| Operation | Primary | Fallback |
|-----------|---------|----------|
| List | `GET /core/transaction/v2/result/summary` | MCP `get-transactions` |
| Detail | `GET /core/transaction/v3/result/execution/{id}` | MCP `trans-get-result-execution-v3` |
| Revert / restore | Core REST | MCP revert/restore tools |

### Transaction gateway (`transaction_gateway.py`)

All writes must use `post_transaction()`:

- Normalizes args and fingerprints requests (SHA-256)
- Cache hit within ~60s TTL → return cached result
- In-flight deduplication via `asyncio.Task` (no duplicate posts from races or SDK retries)
- Always `call_tool_unvalidated` for `trans-post-transaction`

Chat HTTP layer adds a second dedup (`app.py` `_CHAT_DEDUP_TTL`) for identical chat payloads.

### Web API (summary)

FastAPI serves `static/` and REST under `/api/…`:

| Area | Examples |
|------|----------|
| Status / MCP | `/api/status`, `/api/tools`, `/api/tools/call`, `/api/resources` |
| Transactions | `/api/transactions`, revert/restore by ID |
| Templates | `/api/templates/virtualnetwork` (schema, preview, dry-run, confirm) |
| Workflows / prompts | `/api/workflows`, `/api/prompts` |
| Chat | `/api/chat/status`, `POST /api/chat` |
| Auth | `/api/auth/login`, `/api/auth/callback`, `/api/auth/status` |

Each handler typically uses `with_client()` — one MCP connect per request (or per EDA chat turn).

### Session and performance

- `session.with_client()` resolves per-user or service `TokenProvider`, connects, runs, closes.
- `list_mcp_tools()` caches MCP `list_tools()` for `EDA_MCP_TOOLS_CACHE_TTL` seconds (default 120).
- Chat loads MCP tool metadata **lazily** when the agent/workflow loop needs it (prefetch paths skip listing).

### Design principles

1. **REST first, MCP fallback** for transactions
2. **Single post gateway** for all `trans-post-transaction`
3. **Unvalidated MCP for writes** to avoid duplicate transactions on SDK retry
4. **Prefetch for reliability** — deterministic routing before LLM
5. **Short-lived MCP sessions** per web request

---

## 3. RBAC and authentication

### Current status

| Layer | Status | Notes |
|-------|--------|-------|
| Service account (CLI / auth-off web) | Done | `EDA_MCP_USER` password grant, auto-refresh |
| Human Keycloak login (web) | Done | OAuth redirect, session cookie, per-user JWT |
| OAuth-only UI | Done | `EDA_WEB_LOGIN_MODE=oauth` hides password form |
| EDA RBAC (per user) | Done | User JWT → EDA Role/ClusterRole on cluster |
| Template field-level RBAC | Done | YAML policy; operator VLAN-field example |
| Confirm tamper protection | Partial | Confirm reuses stored dry-run `tx_args` |
| Multi-template policies | Future | Engine is template-id keyed; VirtualNetwork today |

### Two-tier security model

```
Human → Keycloak login → JWT (groups) → EDA API/MCP (ClusterRole)
                              ↓
                    field_policies.yaml (template UI only)
```

**EDA RBAC** controls resources, tables, URLs, and transactions in the cluster.

**MCP field RBAC** is an extra layer on the **web template UI** only. It does not replace EDA permissions. EDA does not support per-field rules inside a CR; field policies are an MCP-client concern.

### Layer 1: Human login (Keycloak)

| `EDA_WEB_AUTH` | Behaviour |
|----------------|-----------|
| `false` (default) | Web uses service account from `.env` |
| `true` | Login required; MCP/REST use the user’s token |

**OAuth flow (production):**

```mermaid
sequenceDiagram
  participant Browser
  participant Web as eda-mcp-web
  participant KC as Keycloak
  participant EDA as EDA MCP/API

  Browser->>Web: GET /api/auth/login
  Web->>Browser: 302 Keycloak authorize
  Browser->>KC: User signs in
  KC->>Browser: 302 /api/auth/callback?code
  Browser->>Web: callback + cookie eda_session
  Web->>EDA: Bearer token from session
```

| File | Role |
|------|------|
| `auth_session.py` | Sessions, OAuth code exchange, token refresh |
| `request_context.py` | Per-request `Request` for token resolution |
| `session.py` | `with_client()` → per-user `TokenProvider` |
| `app.py` | Auth middleware, `/api/auth/*` |

**Environment:**

```bash
EDA_WEB_AUTH=true
EDA_WEB_CLIENT_ID=eda-mcp
EDA_WEB_CLIENT_SECRET=<Keycloak Credentials tab>
EDA_WEB_REDIRECT_URI=https://127.0.0.1:8443/api/auth/callback   # must match Keycloak exactly
EDA_WEB_LOGIN_MODE=oauth
```

**Service account (automation / `EDA_WEB_AUTH=false`):**

```bash
EDA_MCP_CLIENT_ID=eda-mcp
EDA_MCP_CLIENT_SECRET=...
EDA_MCP_USER=...
EDA_MCP_PASS=...
# or short-lived EDA_TOKEN for quick tests
```

`TokenProvider` (`auth.py`) refreshes JWTs before expiry (`EDA_TOKEN_REFRESH_BUFFER_SECONDS`, default 60s).

**Lab demo users (example):**

- `eda-operator-demo` — groups `eda-operator` / `eda-operators`; ClusterRole `eda-operator`
- `eda-mcp-agent` — admin-style service path for automation

### Layer 2: EDA RBAC (cluster)

Keycloak **groups** map to EDA **Role** / **ClusterRole** CRs. Permissions are unioned across groups.

| Rule type | Scope | Example |
|-----------|-------|---------|
| `resourceRules` | GVK in namespace | `virtualnetworks` `readPropose` |
| `tableRules` | EDB/EQL paths | `.**` `read` |
| `urlRules` | REST endpoints | `/core/mcp/**` `read` |

| Permission | Meaning |
|------------|---------|
| `read` | List/get |
| `readWrite` | Create, update, delete, commit |
| `readPropose` | Dry-run / propose only |
| `none` | Deny |

Example **eda-operator** ClusterRole (lab): `virtualnetworks` → `readPropose`; transactions read; EDB tables read; `/core/mcp/**` read. Operators can dry-run template changes; commit requires appropriate EDA roles.

### Layer 3: Template field-level RBAC (MCP)

- **Read all** fields in the UI; **edit subset** per Keycloak group
- **Server enforcement** on preview, dry-run, chat template tools (not UI-only)

Default policy: `eda_mcp_client/web/field_policies.yaml`

```yaml
templates:
  virtualnetwork:
    groups:
      eda-admin:
        editable: "*"
      eda-operator:
        editable:
          - profile
          - name
          - namespace
          - vlan_id
          - vlan_name
          - interface_selectors
          - vlan_filter
          - vlan_qos
          - vlan_egress_filter
          - vlan_egress_qos
```

Enable:

```bash
EDA_FIELD_POLICY_ENABLED=true
# EDA_FIELD_POLICY_PATH=/path/to/field_policies.yaml
```

Requires `EDA_WEB_AUTH=true` for per-user groups. With auth off, policy is effectively full edit.

| Function (`field_policy.py`) | Purpose |
|------------------------------|---------|
| `annotate_schema()` | `editable: true/false` on schema fields |
| `enforce_writable_args()` | Strip/reject non-editable fields (403) |
| `get_request_groups()` | Groups from current session JWT |

**Enforcement:** template GET schema, preview, dry-run, confirm; chat `create_vnet_template` / `get_vnet_template_schema`. UI greys out read-only fields; server still validates on API.

### End-to-end: operator dry-runs a VNet

1. Log in via Keycloak → session cookie; JWT includes `eda-operator`
2. Templates tab loads annotated schema (e.g. router fields `editable: false`)
3. Operator edits allowed VLAN fields → **Dry run**
4. `field_policy` filters POST body; MCP uses operator JWT → EDA `readPropose`
5. **Confirm** posts stored `tx_args`; EDA enforces commit permission

### RBAC gaps / future work

1. Stronger confirm tamper protection (server-side dry-run store)
2. More templates in `field_policies.yaml`
3. Group policy admin UI (today YAML-only)
4. Field-level audit log

---

## 4. EDA MCP server tools (native)

The cluster MCP server registers Nokia EDA tools (exact set depends on EDA version and `MCPSettings`). The client **forwards** calls via `EdaMcpClient.call_tool()` (with structured-content fallback where needed).

| MCP tool name | Typical use in client |
|---------------|------------------------|
| `list-eda-resources` | List CRs (wrapped by local `list_eda_resources`) |
| `get-eda-resource` | Get one CR (wrapped by `get_eda_cr`) |
| `eql` | EQL (wrapped by `query_eda_view`, `run_eda_eql`) |
| `list-workflows` | Workflow runs (`list_eda_workflow_runs`) |
| `get-transactions` | Fallback transaction list |
| `trans-post-transaction` | **All writes** (via `transaction_gateway`) |
| `trans-get-*`, revert/restore | Transaction detail and undo |
| `get-custom-resource-schema` | Workflow schema |
| `rotate-node-certificate` | Certificate workflow |

MCP **prompts** (`create-fabric`, `deploy-fabric`, …) use `get_prompt`. MCP **resources** use `read_resource` or local doc mirrors.

---

## 5. Client-developed “local” tools (chat + web)

Defined in `chat.py` (`LOCAL_TOOLS`) and executed by `execute_tool()`.

### Read / query

| Local tool | Implementation summary |
|------------|-------------------------|
| `read_eda_docs` | `docs.eda.dev/26.4` (`eda_docs.py`) |
| `lookup_eda_crd` | `crd.eda.dev` (`eda_crd.py`) |
| `list_eda_toponodes` | MCP `list-eda-resources` / `toponode` |
| `list_eda_resources` / `get_eda_cr` | `cr_catalog.py` + MCP |
| `list_eda_transactions` / `get_eda_transaction_detail` | `transactions.py` |
| `query_eda_view` / `run_eda_eql` | EQL views + MCP `eql` |
| `list_eda_workflow_runs` / catalog / prompts | MCP workflows + prompts |

### Workflows and writes (gated)

| Local tool | Summary |
|------------|---------|
| `run_eda_prompt` | MCP `get_prompt` |
| `start_workflow` / `run_eda_workflow_definition` | WorkflowDefinition → `trans-post-transaction` |
| `get_vnet_template_schema` / `create_vnet_template` | Template + field policy |
| `trans-post-transaction` | Only via `transaction_gateway` |

### General / web

| `web_search` / `fetch_url` | Public web (httpx) |

`tool_router.py` normalizes aliases; `LOCAL_ONLY_TOOLS` prevents double-exposing raw MCP names to the LLM.

---

## 6. Other client-developed modules (non-LLM)

| Module | Purpose |
|--------|---------|
| `query_resolver.py` | NL → prefetch plans |
| `workflow_executor.py` | Fabric workflows, confirm/undo |
| `transaction_gateway.py` | Deduplicated posts |
| `field_policy.py` | Template field RBAC |
| `prompt_workflow.py` | Workflow agent mode |
| `service_templates/` | VirtualNetwork CR build |
| `formatters.py` | Tables and markdown replies |

---

## 7. Chat agent — request flow

`POST /api/chat` routing (in order):

```mermaid
flowchart TD
    A[POST /api/chat] --> B{try_chat_meta_reply}
    B -->|model / who are you| Z[Instant reply]
    B -->|no| C{should_route_general_chat}
    C -->|no EDA signals| D[_run_general_chat]
    C -->|EDA| E[with_client MCP]
    E --> F[run_chat prefetch / agent]
```

**Fast paths:** meta reply; general chat (no MCP); prefetch (`show vnets`, …) without LLM.

**Slow paths:** EDA agent loop; workflow agent; general chat + `web_search`.

| `CHAT_AGENT_MODE` | Behavior |
|-------------------|----------|
| `prefetch` (default) | Resolver first; read-only MCP catalog in casual chat |
| `full` | LLM picks all tools |

`WORKFLOW_WRITE_TOOLS` blocked in casual chat unless explicit workflow intent.

---

## 8. LLM configuration

OpenAI-compatible `POST …/chat/completions`.

| Variable | Default (lab) |
|----------|----------------|
| `CHAT_PROVIDER` | `ollama` |
| `CHAT_API_BASE` | `http://127.0.0.1:11434/v1` |
| `CHAT_MODEL` | `qwen3:8b` |
| `CHAT_ENABLE_WEB` | `true` |
| `CHAT_KEEP_ALIVE` | `30m` (Ollama) |
| `CHAT_MAX_TOKENS` | optional `num_predict` cap |

`GET /api/chat/status` — model, agent mode, Ollama reachability (login required if `EDA_WEB_AUTH=true`).

OpenAI: set `CHAT_PROVIDER=openai`, `CHAT_API_KEY`, and model name.

---

## 9. Tuning performance

| Variable | Effect |
|----------|--------|
| `CHAT_KEEP_ALIVE` | Keep Ollama model loaded |
| `CHAT_MAX_TOKENS` | Shorter/faster generations |
| `CHAT_ENABLE_WEB=false` | Skip web search latency |
| `CHAT_AGENT_MODE=prefetch` | Prefer deterministic paths |
| `EDA_MCP_TOOLS_CACHE_TTL` | Cache MCP tool list |

Use prefetch phrasing (`show …`, `list …`); ensure `ollama serve` and matching `ollama pull`.

---

## 10. CLI vs chat

| Task | CLI | Chat |
|------|-----|------|
| MCP tools | `eda-mcp list-tools` | Lazy load in agent loop |
| Native tool | `call-tool` | Wrappers / agent |
| Templates | REST `/api/templates/…` | `create_vnet_template` |

CLI has no LLM agent.

---

## 11. Summary

- **Architecture:** CLI, library, FastAPI web → MCP + REST, with transaction gateway and prefetch-first chat.
- **RBAC:** Keycloak human login, EDA ClusterRoles, optional template field policies.
- **Tools:** Native EDA MCP + rich local tool layer for the LLM.
- **LLM:** Ollama by default; env-tunable latency and behavior.

---

## References

- [ARCHITECTURE.md](./ARCHITECTURE.md) — full web API tables and diagrams
- [RBAC.md](./RBAC.md) — Keycloak client setup and demo users
- [TESTING.md](./TESTING.md)
- `.env.example`

## SROS BGP EVPN / VPN-IPv4 routes vs EQL (2026-08-12)

EDA EQL for SR OS exposes BGP **counts** and **installed** tables, not the per-route EVPN/VPN RIB that TiMOS CLI shows.

| CLI | EQL status | Closest EQL proxy |
|-----|------------|-------------------|
| `show router bgp routes evpn` (+ subtypes) | **CLI-only** per-route | `…bgp.statistics.routes-per-family.evpn` / `…family-prefix.evpn` |
| `… evpn ip-prefix` / `… hunt` | **CLI-only** | VPRN `…service.vprn.route-table.unicast.ipv4.route` (installed T5-ish) |
| `… evpn mac` | **CLI-only** | `…service.vpls.fdb.mac` (often empty ≠ no BGP MAC) |
| `… evpn auto-disc` / eth-seg / incl-mcast / smet / … | **CLI-only** | family / routes-per-family EVPN; ES state under `service.system.bgp.evpn.ethernet-segment` |
| `show router bgp routes vpn-ipv4` / hunt | **CLI-only** | `…family-prefix.vpn-ipv4` / `routes-per-family.vpn-ipv4` |
| (bonus) BGP IPv4 unicast RIB | **Real EQL** | `…router.bgp.rib.ipv4-unicast.{local-rib,rib-in-out…}.routes` |

SRL parity: `.namespace.node.srl…bgp-rib.afi-safi.evpn…` has real T2/T5 (and T1/T3/T4) local-rib + rib-in/out.

Chat catalog: aliases titled `SROS · BGP EVPN …` / `SROS · BGP vpn-ipv4` with `cli_only` + honest descriptions. Re-verified via native autocomplete on `kind-eda-demo-wsl2` / `clab-3-tier-leaf-spine-dcgw`: `bgp.rib` has only ipv4/ipv6-unicast + label families — no `evpn` / `vpn-ipv4` leaves; `.bgp.routes.` has no completions.

