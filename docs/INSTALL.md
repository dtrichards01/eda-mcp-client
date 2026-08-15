# Installation — eda-mcp-client web UI

Concise setup for the MCP client and chat web UI on WSL (or Linux). For LLM tuning see [LLM_CONFIGURATION.md](LLM_CONFIGURATION.md).

## Prerequisites

- **WSL2** (recommended on Windows) or Linux
- **Python 3.11+**
- **[uv](https://docs.astral.sh/uv/)** package manager
- Running **EDA** cluster with MCP enabled (`mcp-settings` CR)
- Keycloak client credentials (default client `eda-mcp`)
- **kubectl** (optional) — only if applying cluster `MCPPromptTemplate` prompts

## Clone and install

```bash
cd ~/Projects
git clone <your-fork-or-origin> eda-mcp-client
cd eda-mcp-client
uv sync --native-tls
cp .env.example .env
```

Edit `.env` (project `.env` wins over stale shell exports — `load_dotenv(override=True)`).

## `.env` — minimum for web UI

```bash
# EDA API (cluster ingress)
EDA_HOST=https://127.0.0.1:9443
EDA_VERIFY_SSL=false

# Password grant (recommended — auto-refresh)
EDA_MCP_CLIENT_ID=eda-mcp
EDA_MCP_CLIENT_SECRET=<from Keycloak>
EDA_MCP_USER=<username>
EDA_MCP_PASS=<password>

# Human login for the browser (OAuth via Keycloak)
EDA_WEB_AUTH=true
EDA_WEB_CLIENT_ID=eda-mcp
EDA_WEB_CLIENT_SECRET=<same as EDA_MCP_CLIENT_SECRET>
EDA_WEB_REDIRECT_URI=https://127.0.0.1:8443/api/auth/callback

# Web UI HTTPS (repo ships dev cert.pem / key.pem)
EDA_MCP_WEB_PORT=8443
EDA_MCP_WEB_SSL_CERT=cert.pem
EDA_MCP_WEB_SSL_KEY=key.pem

# Chat LLM (optional — prefetch handles most EDA queries without LLM)
CHAT_PROVIDER=ollama
CHAT_API_BASE=http://127.0.0.1:11434/v1
CHAT_API_KEY=ollama
CHAT_MODEL=qwen3:8b
CHAT_AGENT_MODE=prefetch
CHAT_KEEP_ALIVE=30m
```

**Notes:**

- Use `EDA_MCP_USER` / `EDA_MCP_PASS` (not `EDA_USERNAME` / `EDA_PASSWORD`).
- `EDA_WEB_CLIENT_SECRET` must match `EDA_MCP_CLIENT_SECRET` — mismatch causes OAuth `invalid_client` loops.
- Without `EDA_WEB_AUTH`, the UI uses headless password grant from `.env` only.

## Start the web UI

Any of:

```bash
uv run eda-mcp-web
uv run eda-mcp-client web
uv run eda-mcp-client web --port 8443
```

With SSL env vars set, uvicorn serves **HTTPS** on the configured port.

## Browser

1. Open **https://127.0.0.1:8443** (accept the self-signed cert warning).
2. Click **Sign in** → Keycloak at your `EDA_HOST` → redirect back.
3. Chat, EQL, Tools, Templates, and Prompts tabs load after auth.

If you see **Login required** on load, sign in — an empty session is not a cluster outage.

## Optional: cluster MCP prompts

Diagnostic workflow prompts (`edgeping`, `islping`, `routelookup`, …) are **`MCPPromptTemplate`** CRs:

```bash
kubectl apply -k artifacts/mcp-prompts/
```

Namespace: `eda-system`. The Prompts tab lists them via MCP `prompts/list` (not a client-only catalog).

## After UI updates

Bump cache bust in `eda_mcp_client/web/static/index.html` (e.g. `app.js?v=…`) and **hard refresh** the browser (Ctrl+Shift+R).

## CLI (no web UI)

```bash
uv run eda-mcp list-tools
uv run eda-mcp call-tool eql --arguments '{"eql":".namespace.resources.cr.core_eda_nokia_com.v1.toponode"}'
```

## More

- [LLM_CONFIGURATION.md](LLM_CONFIGURATION.md) — swap Ollama model or OpenAI-compatible API
- [TESTING.md](TESTING.md) — unit tests
- [TECH_NOTE.md](TECH_NOTE.md) — architecture and routing detail
