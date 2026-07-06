import os
import httpx
from dotenv import load_dotenv

load_dotenv()

base = os.environ["CHAT_API_BASE"].rstrip("/")
key = os.environ["CHAT_API_KEY"]
model = os.environ.get("CHAT_MODEL", "gpt-4o-mini")

for verify in (True, False):
    try:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "say ok"}]},
            timeout=60,
            verify=verify,
        )
        print(f"verify={verify} status={r.status_code} body={r.text[:200]}")
    except Exception as e:
        print(f"verify={verify} error={type(e).__name__}: {e}")
