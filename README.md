# EDA MCP Client

Python MCP client for [Nokia Event-Driven Automation](https://docs.eda.dev/)'s built-in MCP server.

The EDA API server exposes MCP over **Streamable HTTP** at `https://<eda-host>/core/mcp`. This client connects with a bearer token, discovers tools/resources/prompts, and invokes them.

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
| `full` | No prefetch; LLM must call tools and iterate (use with `qwen2.5`, `llama3.1`, or OpenAI) |

```bash
CHAT_AGENT_MODE=full
CHAT_MODEL=qwen2.5:7b
```
## Documentation

- [Architecture](docs/ARCHITECTURE.md) — system design, MCP tools, chat flows, API endpoints, configuration
- [Testing](docs/TESTING.md) — test suite guide, patterns, and how to run tests
