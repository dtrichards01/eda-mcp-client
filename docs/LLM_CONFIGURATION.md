# LLM configuration — chat backend

How the web chat chooses between **prefetch (no LLM)** and an **OpenAI-compatible LLM API**. Tuning detail for Qwen/Ollama: see also `~/.cursor/skills/eda-mcp/reference-qwen.md` (or repo `docs/QWEN-OPTIMIZATION.md`).

## How chat routing works

```
User message
  → should_route_general_chat()     # EDA + prior context checked first
  → resolve_prefetch_calls()        # query_resolver.py — no LLM
  → if match: execute_tool + format_tool_display → return
  → if general knowledge: short LLM reply (no MCP tools)
  → if EDA miss + agent mode: LLM + MCP tools (slow)
```

**Default:** `CHAT_AGENT_MODE=prefetch`. List queries, EQL views, services/fabrics cards, diagnostic phrases (`edgeping`, `islping`, …), and multi-turn follow-ups (`for leaf-1`) use **prefetch** and never call the LLM.

The LLM is used for:

- Non-EDA general chat
- Ambiguous queries with no planner match
- `CHAT_AGENT_MODE=full` (debug only — unreliable tool-calling on Ollama)

Implementation: `eda_mcp_client/web/chat.py` (`ChatConfig.load`, `_run_prefetch`, `_run_general_chat`).

## Environment variables (from code)

All chat LLM settings are read via `os.getenv` in `chat.py`. There is **no** `OLLAMA_*`, `QWEN_*`, or `LLM_URL` variable — use `CHAT_*` instead.

| Variable | Default | Purpose |
|----------|---------|---------|
| `CHAT_PROVIDER` | `ollama` | `ollama` or any other value (treated as OpenAI-compatible) |
| `CHAT_API_BASE` | `http://127.0.0.1:11434/v1` (ollama) or `https://api.openai.com/v1` | OpenAI-compatible base URL |
| `CHAT_API_KEY` | `ollama` (ollama) or required | API key / placeholder |
| `CHAT_MODEL` | `qwen3:8b` (ollama) or `gpt-4o-mini` | Model name sent to the API |
| `CHAT_AGENT_MODE` | `prefetch` | `prefetch` \| `full` |
| `CHAT_ENABLE_WEB` | `true` | Web search tools for general chat |
| `CHAT_VERIFY_SSL` | `true` | TLS verify for LLM HTTP client |
| `CHAT_MAX_TOOL_ROUNDS` | `12` | Cap agent tool loops |
| `CHAT_MAX_TOKENS` | unset | Max generation tokens (Ollama payload) |
| `CHAT_KEEP_ALIVE` | `30m` | Ollama `keep_alive` (model stay loaded) |
| `CHAT_WEB_TIMEOUT` | `8` | Web search read timeout (seconds) |
| `CHAT_FETCH_TIMEOUT` | `10` | URL fetch timeout (seconds) |
| `CHAT_WEB_HTML_FALLBACK` | `true` | HTML fallback for fetch |

Related (not LLM, but chat UX):

| Variable | Purpose |
|----------|---------|
| `EDA_MCP_TOOLS_CACHE_TTL` | MCP tool list cache (seconds) |

Configure in project `.env` (see [INSTALL.md](INSTALL.md)).

## Default: Qwen via Ollama

```bash
CHAT_PROVIDER=ollama
CHAT_API_BASE=http://127.0.0.1:11434/v1
CHAT_API_KEY=ollama
CHAT_MODEL=qwen3:8b
CHAT_AGENT_MODE=prefetch
CHAT_KEEP_ALIVE=30m
CHAT_MAX_TOKENS=512          # optional
CHAT_ENABLE_WEB=false        # optional — faster if you don't need web search
```

```bash
ollama serve
ollama pull qwen3:8b
```

**WSL:** if Ollama runs on the Windows host, set `CHAT_API_BASE=http://<windows-host-ip>:11434/v1`.

## Swap to another Ollama model

```bash
CHAT_PROVIDER=ollama
CHAT_MODEL=qwen2.5:7b   # or llama3.2, etc.
```

Keep `CHAT_AGENT_MODE=prefetch`. Expand prefetch planners in `query_resolver.py` rather than relying on the new model for routing.

## Swap to OpenAI (or any OpenAI-compatible API)

```bash
CHAT_PROVIDER=openai
CHAT_API_BASE=https://api.openai.com/v1
CHAT_API_KEY=sk-...
CHAT_MODEL=gpt-4o-mini
CHAT_AGENT_MODE=prefetch
```

Works with **LiteLLM**, **local vLLM**, **Azure OpenAI**, etc. — any server that implements `/v1/chat/completions`:

```bash
CHAT_PROVIDER=openai
CHAT_API_BASE=http://127.0.0.1:4000/v1    # LiteLLM example
CHAT_API_KEY=<key-if-required>
CHAT_MODEL=claude-3-5-sonnet              # model string your proxy expects
```

No code changes required — only `.env`.

## Files that matter

| File | Role |
|------|------|
| `.env` | All `CHAT_*` settings |
| `eda_mcp_client/web/chat.py` | `ChatConfig`, LLM HTTP calls, prefetch vs agent |
| `eda_mcp_client/web/query_resolver.py` | Prefetch planners (extend here first) |
| `eda_mcp_client/web/intent_router.py` | Fast intent routing before LLM |
| `eda_mcp_client/launcher.py` | Loads `.env` with `override=True` |

## Tuning notes

- **Biggest latency win:** keep `CHAT_AGENT_MODE=prefetch` and add planners — see `reference-qwen.md` checklist.
- **Avoid** `CHAT_AGENT_MODE=full` in normal use.
- **Ollama cold start:** set `CHAT_KEEP_ALIVE=30m`.
- **Debug prefetch vs LLM:** API response `agent_steps` — `phase: "prefetch"` means no LLM call.

## Verify LLM is reachable

```bash
# Ollama
curl -s http://127.0.0.1:11434/api/tags

# OpenAI-compatible
curl -s "$CHAT_API_BASE/models" -H "Authorization: Bearer $CHAT_API_KEY"
```

## Related lab projects (Aug 2026)

| Project | Chat impact | Docs / skills |
|---------|-------------|---------------|
| **Microsegmentation demo** | List/show grouptag, associationpolicy, microsegmentationpolicy via prefetch | Repo eda-microsegmentation-demo; skill microsegmentation-reference.md |
| **DCI labs** | Service/fabric/interconnect prefetch | eda-dci skill |
| **Alarm watch** | Separate headless WSS feed | eda-alarm-watch skill |

Qwen tuning checklist: reference-qwen.md. Cross-project index: projects.md under ~/.cursor/skills/eda/

