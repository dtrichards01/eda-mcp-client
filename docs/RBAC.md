# Authentication and RBAC

This document describes the current security model for **eda-mcp-client** — human login via Keycloak, EDA-native RBAC, and MCP-layer template field policies.

## Where we are now

| Layer | Status | Notes |
|-------|--------|-------|
| Service account (CLI / default web) | **Done** | `EDA_MCP_USER` / password grant, auto-refresh |
| Human Keycloak login (web) | **Done** | OAuth redirect, session cookie, per-user token |
| OAuth-only login UI | **Done** | Password form hidden; `EDA_WEB_LOGIN_MODE=oauth` |
| EDA RBAC (per user) | **Done** | Each human's JWT → EDA Role/ClusterRole enforcement |
| Template field-level RBAC | **Done** | YAML policy, operator VLAN-only edit example |
| Confirm tamper protection | **Partial** | Dry-run args filtered; confirm reuses stored `tx_args` |
| Multi-template policies | **Future** | Policy engine is template-id keyed; only VirtualNetwork today |

## Security layers (two tiers)

```
Human → Keycloak login → JWT (groups) → EDA API/MCP (ClusterRole)
                              ↓
                    MCP field_policy.yaml (template UI only)
```

**EDA RBAC** controls what resources, tables, URLs, and transactions a user can access in the cluster.

**MCP field RBAC** is an additional layer on the web template UI only. It does not replace EDA permissions — it restricts which form fields a Keycloak group may edit when using VirtualNetwork templates. EDA still enforces commit rights.

EDA does **not** support per-field rules inside a CR. Field policies are an MCP-client concern.

---

## Layer 1: Human login (Keycloak)

### Modes

| `EDA_WEB_AUTH` | Behaviour |
|----------------|-----------|
| `false` (default) | Web UI uses service account from `.env` |
| `true` | Login required; each browser session uses that user's Keycloak token |

### Login flow (production / OAuth)

```mermaid
sequenceDiagram
  participant Browser
  participant Web as eda-mcp-web
  participant KC as Keycloak (EDA realm)
  participant EDA as EDA MCP/API

  Browser->>Web: GET /api/auth/login
  Web->>Browser: 302 Keycloak authorize URL
  Browser->>KC: User signs in
  KC->>Browser: 302 /api/auth/callback?code&state
  Browser->>Web: GET /api/auth/callback
  Web->>KC: Exchange code for tokens
  Web->>Browser: Set-Cookie eda_session + 302 /
  Browser->>Web: API calls with cookie
  Web->>EDA: MCP/REST with user's Bearer token
```

### Key files

| File | Role |
|------|------|
| `eda_mcp_client/web/auth_session.py` | Sessions, OAuth code exchange, token refresh |
| `eda_mcp_client/web/request_context.py` | Per-request `Request` via contextvars |
| `eda_mcp_client/web/session.py` | `with_client()` → per-user `TokenProvider` |
| `eda_mcp_client/web/app.py` | Auth middleware, `/api/auth/*` routes |

### Environment variables

```bash
EDA_WEB_AUTH=true
EDA_WEB_CLIENT_ID=eda-mcp
EDA_WEB_CLIENT_SECRET=<from Keycloak Credentials tab>
EDA_WEB_REDIRECT_URI=http://127.0.0.1:8080/api/auth/callback
EDA_WEB_LOGIN_MODE=oauth          # oauth (default) | password (dev only)
```

`EDA_WEB_CLIENT_*` falls back to `EDA_MCP_CLIENT_*` when unset.

### Keycloak client requirements

On the `eda-mcp` client in the **eda** realm:

- **Valid redirect URI:** must match `EDA_WEB_REDIRECT_URI` exactly
- **Authorization code** flow enabled
- **Client authentication** ON (confidential client)
- **Groups mapper** on client (adds `groups` claim to JWT) — required for field RBAC
- Direct access grants: only needed if `EDA_WEB_LOGIN_MODE=password` (dev)

### API endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /api/auth/config` | Public auth state (`auth_enabled`, `logged_in`, `user`, `login_mode`) |
| `GET /api/auth/login` | Redirect to Keycloak OAuth |
| `GET /api/auth/callback` | OAuth callback → session cookie |
| `POST /api/auth/login` | Password grant (404 when `login_mode=oauth`) |
| `POST /api/auth/logout` | Clear session |

### Middleware

When `EDA_WEB_AUTH=true`, all `/api/*` except `/api/auth/*` and `/api/status` return **401** without a valid session.

`/api/status` returns `connected: false`, `error: "Login required"` when auth is on but user is not logged in.

### JWT groups extraction

From `auth_session._user_from_token()`:

- `preferred_username` / `username` / `sub` → display name
- `groups` claim (list) — from Keycloak group membership mapper
- `realm_access.roles` — appended to groups list

These groups drive MCP field policy resolution.

### Demo users (lab)

| User | Password | Keycloak groups | EDA ClusterRole |
|------|----------|-----------------|-----------------|
| `eda-operator-demo` | `eda-operator-demo-pass` | `eda-operator`, `eda-operators` | `eda-operator` (readPropose VNets, read tables) |
| `eda-mcp-agent` | `eda-mcp-agent-pass` | `system-administrator` | `system-administrator` |

---

## Layer 2: EDA RBAC (cluster)

EDA maps Keycloak **groups** to **Role** / **ClusterRole** CRs. Permissions are unioned across all groups a user belongs to.

### Rule types

| Type | Scope | Example |
|------|-------|---------|
| `resourceRules` | GVK in namespace | `virtualnetworks` readPropose |
| `tableRules` | EDB/EQL paths | `.**` read |
| `urlRules` | REST endpoints | `/core/mcp/**` read |

### Permission levels

| Permission | Meaning |
|------------|---------|
| `read` | List/get |
| `readWrite` | Create, update, delete, commit |
| `readPropose` | Dry-run / propose only |
| `none` | Explicit deny |

### Demo operator ClusterRole

`eda-operator` ClusterRole (lab):

- `virtualnetworks` → `readPropose`
- `transactions`, `transactionresults` → `read`
- EDB tables → `read`
- `/core/mcp/**` → `read`

Operators can dry-run template changes but need appropriate EDA roles to commit.

---

## Layer 3: Template field-level RBAC (MCP)

### Design intent

- **Read all** template fields in the UI
- **Edit subset** per Keycloak group (e.g. operators edit VLAN fields only)
- **Server enforcement** on all write paths (not UI-only)

### Policy file

Default: `eda_mcp_client/web/field_policies.yaml`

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

- Matching groups are **unioned**
- Any group with `editable: "*"` grants full edit
- Unmatched users fall back to `default` group policy
- Wildcards supported (`vlan_*`)

### Enable

```bash
EDA_FIELD_POLICY_ENABLED=true
# optional override:
# EDA_FIELD_POLICY_PATH=/path/to/field_policies.yaml
```

Requires `EDA_WEB_AUTH=true` for meaningful per-user groups. With auth off, policy is disabled (full edit).

### Key file

`eda_mcp_client/web/field_policy.py`

| Function | Purpose |
|----------|---------|
| `annotate_schema()` | Adds `editable: true/false` on each field + `field_policy` metadata |
| `enforce_writable_args()` | Strips/rejects non-editable fields (403) |
| `get_request_groups()` | Reads groups from current session |

### Enforcement points

| Path | Enforcement |
|------|-------------|
| `GET /api/templates/virtualnetwork` | Schema annotated with `editable` flags |
| `POST .../preview` | Args filtered before CR build |
| `POST .../dry-run` | Args filtered before transaction |
| Chat `create_vnet_template` | Same filter |
| Chat `get_vnet_template_schema` | Same annotated schema |
| `POST .../confirm` | Uses `tx_args` from dry-run (client-held); EDA RBAC on commit |

### UI behaviour

- Non-editable fields render **read-only** (greyed out)
- `collectVnetTemplateArgs()` skips disabled/readOnly inputs
- Server still validates — clients can bypass UI via raw API

---

## End-to-end: operator creates a VNet

1. Operator opens http://127.0.0.1:8080 → **Log in** → Keycloak
2. Session cookie set; JWT groups include `eda-operator`
3. Templates tab loads schema — IRB/router fields visible but `editable: false`
4. Operator edits VLAN fields, runs **Dry run**
5. `field_policy` allows only editable keys in POST body
6. MCP calls EDA with operator JWT → `readPropose` on VirtualNetwork
7. **Confirm** posts stored `tx_args` — EDA enforces commit permission

---

## Configuration reference

```bash
# Service account (automation / auth-off mode)
EDA_MCP_CLIENT_ID=eda-mcp
EDA_MCP_CLIENT_SECRET=...
EDA_MCP_USER=eda-mcp-agent
EDA_MCP_PASS=...

# Human login
EDA_WEB_AUTH=true
EDA_WEB_CLIENT_ID=eda-mcp
EDA_WEB_CLIENT_SECRET=...
EDA_WEB_REDIRECT_URI=http://127.0.0.1:8080/api/auth/callback
EDA_WEB_LOGIN_MODE=oauth

# Field RBAC
EDA_FIELD_POLICY_ENABLED=true
# EDA_FIELD_POLICY_PATH=...
```

---

## Known gaps / future work

1. **Confirm tamper protection** — server-side store of approved dry-run args keyed by session
2. **Additional templates** — extend `field_policies.yaml` for new template IDs
3. **Group → policy admin UI** — today YAML-only
4. **Audit log** — who changed which field (not implemented)
5. **Password login** — kept behind `EDA_WEB_LOGIN_MODE=password` for local dev only

---

## Tests

```bash
PYTHONPATH=. .venv/bin/python -m unittest tests.test_auth_session tests.test_field_policy -v
```

See [TESTING.md](TESTING.md) for the full suite.
