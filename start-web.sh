#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export UV_NATIVE_TLS=1
if [[ -x .venv/bin/eda-mcp-web ]]; then
  exec .venv/bin/eda-mcp-web "$@"
fi
exec uv run --no-sync eda-mcp-web "$@"
