#!/usr/bin/env bash
# Build a single-file eda-mcp-client binary for distribution (Linux x86_64).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
OUT="$ROOT/dist/release"
PY="$ROOT/.venv/bin/python"

echo "==> Installing PyInstaller (if needed)"
if ! "$PY" -c "import PyInstaller" 2>/dev/null; then
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$PY" pyinstaller
  else
    "$PY" -m pip install pyinstaller
  fi
fi

echo "==> Building binary"
"$PY" -m PyInstaller "$ROOT/eda-mcp-client.spec" --noconfirm --clean

mkdir -p "$OUT"
cp -f "$ROOT/dist/eda-mcp-client" "$OUT/"
cp -f "$ROOT/.env.example" "$OUT/.env.example"
cat > "$OUT/README.txt" <<'EOF'
EDA MCP Client — standalone binary

1. Copy eda-mcp-client and .env.example into a folder on the target machine.
2. cp .env.example .env and set EDA_HOST plus Keycloak credentials.
3. Run:
     ./eda-mcp-client web
   Open http://127.0.0.1:8080

CLI examples:
  ./eda-mcp-client list-tools
  ./eda-mcp-client web --port 9090

Requires network access to your EDA cluster. Linux x86_64 only (build on same OS family).
EOF

ARCHIVE="$ROOT/dist/eda-mcp-client-linux-x86_64.tar.gz"
tar -czf "$ARCHIVE" -C "$OUT" .
echo "==> Done"
echo "    Binary:  $OUT/eda-mcp-client"
echo "    Bundle:  $ARCHIVE"
ls -lh "$OUT/eda-mcp-client" "$ARCHIVE"
