# EDA MCP Client

Python MCP client for [Nokia Event-Driven Automation](https://docs.eda.dev/)'s built-in MCP server.

The EDA API server exposes MCP over **Streamable HTTP**

**Quick start:** [docs/INSTALL.md](docs/INSTALL.md) (web UI + `.env`) · [docs/LLM_CONFIGURATION.md](docs/LLM_CONFIGURATION.md) (chat LLM backend) at `https://<eda-host>/core/mcp`. This client connects with a bearer token, discovers tools/resources/prompts, and invokes them.

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- A running EDA cluster with `MCPSettings` enabled (`mcp-settings` CR)
- A valid EDA bearer token or Keycloak client credentials

## Setup

```bash
cd ~/Projects/eda-mcp-client
uv sync --native-tls
cp .env.example .env
# Edit .env with your credentials
```

## Authentication

### Token auto-refresh

`eda token` access tokens are short-lived (~5 minutes). **Do not rely on `EDA_TOKEN` for long-running clients.**

Instead, use the Keycloak **password grant**. The client stores the returned `refresh_token` and automatically:

1. Refreshes the access token ~60 seconds before JWT expiry (`EDA_TOKEN_REFRESH_BUFFER_SECONDS`)
2. Falls back to a new password grant if the refresh token expires

```bash
export EDA_HOST=https://localhost:9443
export EDA_VERIFY_SSL=false
export EDA_MCP_CLIENT_ID=eda-mcp
export EDA_MCP_CLIENT_SECRET=<from Keycloak>
export EDA_MCP_USER=<service-account>
export EDA_MCP_PASS=<password>
```

Optional: seed a refresh token directly with `EDA_REFRESH_TOKEN` plus client credentials.


**Pre-issued token** (quickest for testing):

```bash
export EDA_TOKEN="$(eda token ...)"   # or paste a token
export EDA_HOST=https://localhost:9443
export EDA_VERIFY_SSL=false
```

**Password grant** (recommended for automation):

```bash
export EDA_HOST=https://localhost:9443
export EDA_MCP_CLIENT_ID=eda-mcp
export EDA_MCP_CLIENT_SECRET=<from Keycloak>
export EDA_MCP_USER=<service account>
export EDA_MCP_PASS=<password>
```

See the [EDA MCP server docs](https://docs.eda.dev/latest/user-guide/mcp-server/) for Keycloak client provisioning.

## CLI usage

```bash
uv run eda-mcp list-tools
uv run eda-mcp list-resources
uv run eda-mcp list-prompts

# Run an EQL query tool
uv run eda-mcp call-tool eql --arguments '{"eql": ".namespace.resources.cr.core_eda_nokia_com.v1.toponode"}'

# Read a resource
uv run eda-mcp read-resource "eda://docs/fabric-docs/v1"
```

## Library usage

```python
import asyncio
from eda_mcp_client import EdaMcpClient

async def main():
    async with EdaMcpClient().connect() as client:
        tools = await client.list_tools()
        print([t.name for t in tools])

asyncio.run(main())
```

## Cursor IDE integration

Add to your Cursor MCP config (`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "eda": {
      "url": "https://localhost:9443/core/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      }
    }
  }
}
```

For OAuth-aware clients, Cursor can discover the EDA authorization server via `/.well-known/oauth-protected-resource`.

## References

- [EDA MCP server user guide](https://docs.eda.dev/latest/user-guide/mcp-server/)
- [Model Context Protocol](https://modelcontextprotocol.io/)


## Web UI

```bash
cd ~/Projects/eda-mcp-client
uv sync --native-tls
uv run eda-mcp-web
```

Open **http://127.0.0.1:8080** in your browser. The UI lists tools, resources, and prompts, and runs MCP calls using credentials from `.env` (with auto-refresh).


### HTTPS for the web UI

**Option A — TLS in the app (simple lab)**

Generate a cert (example with OpenSSL):

```bash
openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 \
  -subj "/CN=127.0.0.1"
```

In `.env`:

```bash
EDA_MCP_WEB_PORT=8443
EDA_MCP_WEB_SSL_CERT=/path/to/cert.pem
EDA_MCP_WEB_SSL_KEY=/path/to/key.pem
EDA_WEB_REDIRECT_URI=https://127.0.0.1:8443/api/auth/callback
```

Add the same redirect URI in Keycloak for the `eda-mcp` client, then restart `./start-web.sh`.

Open **https://127.0.0.1:8443** (accept the self-signed warning in the browser, or use [mkcert](https://github.com/FiloSottile/mkcert) for a trusted local cert).

**Option B — reverse proxy (recommended for production)**

Run the app on HTTP locally (`127.0.0.1:8080`) and terminate TLS with **nginx**, **Caddy**, or your ingress. Set `EDA_WEB_REDIRECT_URI` to the public `https://` URL users hit.

### Web human login (Keycloak)

By default the web UI uses the **service account** credentials from `.env` (`EDA_MCP_USER` / `EDA_MCP_PASS` or `EDA_TOKEN`). Every browser session shares the same EDA identity and RBAC.

Enable **human login** when operators should sign in with their own Keycloak accounts so MCP calls run under **per-user EDA RBAC** (groups/roles from the user JWT).

| Mode | When to use |
|------|-------------|
| Service account (default) | Local dev, automation, single shared operator |
| Human login (`EDA_WEB_AUTH=true`) | Shared web UI where each user acts as themselves |

#### Environment variables

```bash
export EDA_WEB_AUTH=true
export EDA_WEB_CLIENT_ID=eda-mcp
export EDA_WEB_CLIENT_SECRET=<Keycloak client secret>
export EDA_WEB_REDIRECT_URI=http://127.0.0.1:8080/api/auth/callback
```

`EDA_WEB_CLIENT_ID` and `EDA_WEB_CLIENT_SECRET` fall back to `EDA_MCP_CLIENT_ID` / `EDA_MCP_CLIENT_SECRET` when unset.

`EDA_HOST` and `EDA_VERIFY_SSL` are still required (they locate the EDA Keycloak realm via the httpproxy).

#### Keycloak redirect URI

In the Keycloak client used for the web UI, add this **Valid redirect URI** (must match `EDA_WEB_REDIRECT_URI` exactly):

```
http://127.0.0.1:8080/api/auth/callback
```

For remote access, use your public UI origin, e.g. `https://eda-ui.example.com/api/auth/callback`.

The client must allow the **authorization code** grant and have the redirect URI registered.

#### Login

**OAuth redirect only** (`EDA_WEB_LOGIN_MODE=oauth`, default):

1. Click **Log in** in the header
2. Browser redirects to Keycloak
3. After sign-in, returns to `/api/auth/callback` and sets session cookie

Password form login is disabled in production mode. Set `EDA_WEB_LOGIN_MODE=password` only for local dev.

#### Template field-level RBAC

On top of EDA roles, restrict which template fields each Keycloak group may edit (all fields remain visible).

```bash
EDA_FIELD_POLICY_ENABLED=true
```

Policy file: `eda_mcp_client/web/field_policies.yaml` — see [docs/RBAC.md](docs/RBAC.md).

#### Behavior

- When `EDA_WEB_AUTH=true`, `/api/*` routes (except `/api/auth/*` and `/api/status`) return **401** until the user is logged in.
- `/api/status` reports `auth.logged_in` and shows `connected: false` with `error: "Login required"` when auth is enabled but there is no session.
- Each logged-in user gets their own `TokenProvider`; EDA tool calls use that user's access token (and refresh token), so EDA enforces that user's permissions.
- `POST /api/auth/logout` clears the session cookie.



### Transactions

```bash
# List all transactions (no ID needed)
uv run eda-mcp list-transactions

# Detail for one transaction
uv run eda-mcp get-transaction 4035
```


### Chat agent mode

| `CHAT_AGENT_MODE` | Behavior |
|-------------------|----------|
| `prefetch` (default) | Deterministic routing for lists, EQL, docs — fast, works with small Ollama models |
| `full` | No prefetch; LLM must call tools and iterate (use with `qwen3`, `qwen2.5`, or OpenAI) |

```bash
CHAT_AGENT_MODE=full
CHAT_MODEL=qwen3:8b
ollama pull qwen3:8b   # first-time download (~5.2 GB)
```
## Documentation

- [Installation](docs/INSTALL.md) — web UI setup, `.env`, OAuth login
- [LLM configuration](docs/LLM_CONFIGURATION.md) — Ollama, OpenAI-compatible APIs, prefetch vs LLM
- [Architecture](docs/ARCHITECTURE.md) — system design, MCP tools, chat flows, API endpoints, configuration
- [Technical note](docs/TECH_NOTE.md) — how the client works today: tools, LLM, chat routing, tuning
- [Testing](docs/TESTING.md) — test suite guide, patterns, and how to run tests

## Template field-level RBAC

On top of EDA Role/ClusterRole, the MCP web UI can restrict which template fields each Keycloak group may edit (all fields remain visible).



Policy file shape (ield_policies.yaml):

- 	emplates.virtualnetwork.groups.<group>.editable — field names or *
- Matching groups are unioned; eda-admin / * grants full edit
- eda-operator example: VLAN-related fields only

Enforced server-side on preview, dry-run, confirm (via dry-run args), and chat create_vnet_template.



## Alarm monitor

See [docs/ALARM_MONITOR.md](docs/ALARM_MONITOR.md) for alarm-triggered diagnostic workflows and the `eda-alarm-monitor` scheduler.
