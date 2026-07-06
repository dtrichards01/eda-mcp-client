"""Wire chat to Ollama and update config."""
from __future__ import annotations

import re
import socket
from pathlib import Path

ROOT = Path.home() / "Projects/eda-mcp-client"

# --- probe Ollama from WSL ---
def probe_ollama() -> str:
    candidates = [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
    ]
    resolv = Path("/etc/resolv.conf")
    if resolv.exists():
        for line in resolv.read_text().splitlines():
            if line.startswith("nameserver"):
                host = line.split()[1]
                candidates.append(f"http://{host}:11434")
    import httpx

    for base in candidates:
        try:
            r = httpx.get(f"{base}/api/tags", timeout=2.0)
            if r.status_code == 200:
                return base
        except Exception:
            continue
    return "http://127.0.0.1:11434"


ollama_base = probe_ollama()
print(f"Ollama base: {ollama_base}")

# pick a tool-capable model if installed
default_model = "llama3.2"
try:
    import httpx

    tags = httpx.get(f"{ollama_base}/api/tags", timeout=3.0).json().get("models", [])
    names = [m.get("name", "").split(":")[0] for m in tags]
    chosen = None
    for preferred in ("llama3.2", "llama3.1", "qwen2.5", "mistral", "gemma2"):
        if preferred in names:
            chosen = preferred
            break
    default_model = chosen or (names[0] if names else default_model)
    print(f"Models: {names[:5]} -> using {default_model}")
except Exception as e:
    print(f"Could not list models ({e}); defaulting to {default_model}")

# --- update chat.py ---
chat_path = ROOT / "eda_mcp_client/web/chat.py"
chat = chat_path.read_text()

new_load = '''    @classmethod
    def load(cls) -> ChatConfig | None:
        provider = os.getenv("CHAT_PROVIDER", "ollama").strip().lower()
        verify_raw = os.getenv("CHAT_VERIFY_SSL")
        if verify_raw is None:
            verify_ssl = os.getenv("EDA_VERIFY_SSL", "false").lower() in ("1", "true", "yes")
        else:
            verify_ssl = verify_raw.lower() in ("1", "true", "yes")

        if provider == "ollama":
            api_base = os.getenv("CHAT_API_BASE", "http://127.0.0.1:11434/v1").rstrip("/")
            api_key = os.getenv("CHAT_API_KEY", "ollama").strip() or "ollama"
            model = os.getenv("CHAT_MODEL", "llama3.2")
        elif provider == "openai":
            api_key = os.getenv("CHAT_API_KEY", "").strip()
            if not api_key:
                return None
            api_base = os.getenv("CHAT_API_BASE", "https://api.openai.com/v1").rstrip("/")
            model = os.getenv("CHAT_MODEL", "gpt-4o-mini")
        else:
            api_key = os.getenv("CHAT_API_KEY", "").strip()
            if not api_key:
                return None
            api_base = os.getenv("CHAT_API_BASE", "").rstrip("/")
            model = os.getenv("CHAT_MODEL", "")
            if not api_base or not model:
                return None

        return cls(
            api_base=api_base,
            api_key=api_key,
            model=model,
            enable_web=os.getenv("CHAT_ENABLE_WEB", "true").lower() in ("1", "true", "yes"),
            verify_ssl=verify_ssl,
            max_tool_rounds=int(os.getenv("CHAT_MAX_TOOL_ROUNDS", "8")),
        )'''

if 'CHAT_PROVIDER' not in chat:
    chat = re.sub(
        r"    @classmethod\n    def load\(cls\) -> ChatConfig \| None:.*?max_tool_rounds=int\(os\.getenv\(\"CHAT_MAX_TOOL_ROUNDS\", \"8\"\)\),\n        \)",
        new_load.rstrip(),
        chat,
        count=1,
        flags=re.S,
    )

# Ollama: omit Authorization header when key is placeholder
if "def _llm_headers" not in chat:
    chat = chat.replace(
        "async def chat_completion(",
        '''def _llm_headers(config: ChatConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if config.api_key and config.api_key not in {"ollama", "local", "none"}:
        headers["Authorization"] = f"Bearer {config.api_key}"
    return headers


async def chat_completion(''',
    )
    chat = chat.replace(
        '    headers = {\n        "Authorization": f"Bearer {config.api_key}",\n        "Content-Type": "application/json",\n    }',
        "    headers = _llm_headers(config)",
    )

chat_path.write_text(chat)

# --- update app.py status + error message ---
app_path = ROOT / "eda_mcp_client/web/app.py"
app = app_path.read_text()
if '"provider"' in app and '"backend"' not in app:
    app = app.replace(
        '"provider": config.api_base if config else None,',
        '"provider": config.api_base if config else None,\n        "backend": os.getenv("CHAT_PROVIDER", "ollama") if config else None,',
    )
if "import os" not in app.split("\n")[:20]:
    app = app.replace("import json\n", "import json\nimport os\n")

app = app.replace(
    'detail="Chat not configured. Set CHAT_API_KEY (and optionally CHAT_API_BASE, CHAT_MODEL) in .env",',
    'detail="Chat not configured. For OpenAI set CHAT_PROVIDER=openai and CHAT_API_KEY. For Ollama set CHAT_PROVIDER=ollama (default) and run ollama serve.",',
)
app_path.write_text(app)

# --- update .env ---
env_path = ROOT / ".env"
env = env_path.read_text()
# Remove old CHAT_ lines
env = re.sub(r"^CHAT_.*$\n?", "", env, flags=re.M)
env = env.rstrip() + f"""
# Chat — Ollama (local, free)
CHAT_PROVIDER=ollama
CHAT_API_BASE={ollama_base}/v1
CHAT_API_KEY=ollama
CHAT_MODEL={default_model}
CHAT_ENABLE_WEB=true
CHAT_VERIFY_SSL=false
"""
env_path.write_text(env + "\n")

# --- .env.example ---
example = ROOT / ".env.example"
ex = example.read_text()
if "CHAT_PROVIDER=ollama" not in ex:
    ex = re.sub(r"\n# Chat assistant.*?(?=\n#|\n*$)", "", ex, flags=re.S)
    ex = ex.rstrip() + """

# Chat assistant — Ollama (default, local/free)
CHAT_PROVIDER=ollama
CHAT_API_BASE=http://127.0.0.1:11434/v1
CHAT_API_KEY=ollama
CHAT_MODEL=llama3.2
CHAT_ENABLE_WEB=true
CHAT_VERIFY_SSL=false

# Or OpenAI (paid):
# CHAT_PROVIDER=openai
# CHAT_API_BASE=https://api.openai.com/v1
# CHAT_API_KEY=sk-...
# CHAT_MODEL=gpt-4o-mini
"""
    example.write_text(ex)

# --- app.js status hint ---
js_path = ROOT / "eda_mcp_client/web/static/app.js"
js = js_path.read_text()
if "Ollama" not in js:
    js = js.replace(
        'el.textContent = `${s.model} · ${s.web_enabled ? "MCP + web" : "MCP only"}`;',
        'const backend = s.backend || "ollama";\n    el.textContent = `${backend} · ${s.model} · ${s.web_enabled ? "MCP + web" : "MCP only"}`;',
    )
    js = js.replace(
        'el.textContent = "Set CHAT_API_KEY in .env to enable (OpenAI-compatible API)";',
        'el.textContent = "Start Ollama (ollama serve) or set CHAT_PROVIDER=openai + CHAT_API_KEY in .env";',
    )
    js_path.write_text(js)

print("Ollama wiring complete.")
