from pathlib import Path
import httpx

app = Path.home() / "Projects/eda-mcp-client/eda_mcp_client/web/app.py"
text = app.read_text()
if "ollama_reachable" not in text and "import httpx" not in text:
    text = text.replace("import os\n", "import os\n\nimport httpx\n")
old = '''        "backend": os.getenv("CHAT_PROVIDER", "ollama") if config else None,
    }'''
new = '''        "backend": os.getenv("CHAT_PROVIDER", "ollama") if config else None,
        "ollama_reachable": _ollama_reachable(config),
    }'''
if "ollama_reachable" not in text and old in text:
    helper = '''

def _ollama_reachable(config: ChatConfig | None) -> bool | None:
    if config is None or os.getenv("CHAT_PROVIDER", "ollama").lower() != "ollama":
        return None
    base = config.api_base.removesuffix("/v1")
    try:
        r = httpx.get(f"{base}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False

'''
    text = text.replace(
        "@app.get(\"/api/chat/status\")",
        helper + "@app.get(\"/api/chat/status\")",
    )
    text = text.replace(old, new)
    app.write_text(text)
    print("app patched")

js = Path.home() / "Projects/eda-mcp-client/eda_mcp_client/web/static/app.js"
jst = js.read_text()
if "ollama_reachable" not in jst:
    jst = jst.replace(
        'el.textContent = `${backend} · ${s.model} · ${s.web_enabled ? "MCP + web" : "MCP only"}`;',
        '''if (s.ollama_reachable === false) {
      el.textContent = `Ollama not running — install from ollama.com, then: ollama pull ${s.model}`;
      if (send) send.disabled = true;
      return;
    }
    el.textContent = `${backend} · ${s.model} · ${s.web_enabled ? "MCP + web" : "MCP only"}`;''',
    )
    js.write_text(jst)
    print("js patched")
