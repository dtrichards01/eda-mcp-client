# Qwen / Ollama — speed & efficiency (eda-mcp-client)

**Goal:** Minimize Qwen `qwen3:8b` invocations. The client is designed so **Python prefetch runs first**; Qwen is only for gaps.

## Architecture (fast path)

```
User query
  → resolve_prefetch_calls()     ← no LLM (query_resolver.py)
  → if match: execute_tool → format_tool_display → return   ← NO Qwen call
  → if no match + general chat: Qwen only (GENERAL_SYSTEM_PROMPT, tiny)
  → if no match + EDA: Qwen + tools (slow — avoid when possible)
```

**Rule:** Every new EDA query pattern should get a **prefetch planner**, not a longer system prompt.

## .env tuning (Ollama + Qwen)

```bash
CHAT_PROVIDER=ollama
CHAT_API_BASE=http://127.0.0.1:11434/v1
CHAT_API_KEY=ollama
CHAT_MODEL=qwen3:8b

# Speed (defaults are already sensible)
CHAT_AGENT_MODE=prefetch          # NEVER use "full" unless debugging tool-calling
CHAT_KEEP_ALIVE=30m               # keep model loaded — avoids cold-start latency
CHAT_MAX_TOKENS=512              # cap generation; tables come from formatters not LLM
CHAT_MAX_TOOL_ROUNDS=6           # lower than 12 if LLM loop is hit often
CHAT_ENABLE_WEB=false            # disable unless user needs external search
CHAT_WEB_TIMEOUT=8
CHAT_FETCH_TIMEOUT=10
```

| Variable | Effect on speed |
|----------|-----------------|
| `CHAT_AGENT_MODE=prefetch` | **Biggest win** — skips LLM for list/EQL/follow-up patterns |
| `CHAT_KEEP_ALIVE=30m` | Avoids reload penalty between messages |
| `CHAT_MAX_TOKENS=512` | Shorter LLM generations when LLM is used |
| `CHAT_MAX_TOOL_ROUNDS=6` | Caps slow multi-tool agent loops |
| `CHAT_ENABLE_WEB=false` | Removes web_search/fetch_url from tool catalog |

## Ollama host tuning

```bash
# Pull quantized model if VRAM/RAM tight (faster inference)
ollama pull qwen3:8b

# Optional Modelfile for lower temperature (tool routing only — prefetch bypasses this)
# FROM qwen3:8b
# PARAMETER temperature 0.2
# PARAMETER num_ctx 8192
```

Run `ollama serve` once; port 11434 already in use = server is up.

**WSL:** App talks to `127.0.0.1:11434`. If Ollama runs on Windows host only, set `CHAT_API_BASE=http://<windows-host-ip>:11434/v1`.

## What prefetch already handles (no Qwen)

Add planners in `query_resolver.py` — do **not** teach Qwen new routes in the system prompt.

| Pattern | Planner |
|---------|---------|
| `list/show` CR types | `plan_list_query` → `auto_tool_calls_for_query` |
| `filter to asn` after allocations | `plan_allocation_followup_from_context` |
| `current state` after BGP | `plan_oper_state_followup_from_context` |
| EVI+VNI → one table | `plan_combine_from_context` |
| `list prompts` / `run prompt X` | `plan_prompt_prefetch` |
| EQL field views (VNI, EVI, allocations) | `match_eql_plans_from_query` |
| EVPN route type / underlay / generic overlay | `plan_service_detail` / `try_service_detail_guidance_reply` |

When prefetch hits, response is built by **`format_tool_display`** — zero tokens from Qwen.

## When Qwen is still called (slow path)

1. **Ambiguous query** — suggestions only, small reply
2. **General knowledge** — `should_route_general_chat` + `GENERAL_SYSTEM_PROMPT` (short, no MCP tools)
3. **Full agent** — `CHAT_AGENT_MODE=full` or prefetch miss + complex multi-step workflow
4. **Workflow/prompt execution** — discovery prefetch + then LLM with `WORKFLOW_MODE_APPENDIX`

### Shrinking the slow path

- `compress_tool_result()` — already limits rows sent back to LLM
- `resolve_mcp_tools_for_chat()` — skips MCP tool load when not needed
- `mcp_tools_to_openai_readonly()` — smaller tool schema for LLM
- `infer_tool_hints()` — injects 1–3 lines, not full routing table

**Avoid:** `CHAT_AGENT_MODE=full` in production — comment in code says Ollama tool_calls are "unreliable".

## Optimization checklist (when adding features)

- [ ] New query pattern → **prefetch planner** in `query_resolver.py` first
- [ ] New field query → **`eql_views.py`** entry before LLM
- [ ] Follow-up utterance → **context planner** (`plan_*_from_context`)
- [ ] Formatter → **`format_tool_display`** so prefetch path needs no LLM summary
- [ ] Test: `python -m unittest tests.test_context_followups -v`
- [ ] Keep `CHAT_AGENT_MODE=prefetch` in `.env`

## Debugging slowness

```bash
# Check if prefetch fired (agent_steps in API response)
curl -s http://127.0.0.1:8080/api/chat -X POST ... | jq '.agent_steps'

# phase: "prefetch" = fast path (no Qwen)
# phase: "agent" / multiple rounds = slow path
```

```bash
# Ollama latency
time curl -s http://127.0.0.1:11434/api/generate -d '{"model":"qwen3:8b","prompt":"hi","stream":false}'
```

## Model choice

| Model | Use |
|-------|-----|
| `qwen3:8b` | Default — good tool calling when prefetch misses |
| `qwen2.5:7b` | Slightly faster; test prefetch coverage first |
| `llama3.2` | Fallback if Qwen unavailable |

Prefer **expanding prefetch** over switching to a larger model.

## Abandoned / slow approaches

- `CHAT_AGENT_MODE=full` for normal EDA list queries
- Longer `SYSTEM_PROMPT_BASE` tool routing table to "help" Qwen
- Letting Qwen choose `list_eda_resources` vs `query_eda_view` without prefetch
- `CHAT_ENABLE_WEB=true` for cluster-only workflows
