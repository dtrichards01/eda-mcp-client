#!/usr/bin/env bash
# Quick check that core show/list queries still hit prefetch planners.
# Run from repo root: ./scripts/verify_prefetch_routing.sh
set -euo pipefail
cd "$(dirname "$0")/.."
uv run python -m pytest tests/test_show_core_prefetch.py tests/test_list_ux_fixes.py -q --tb=short
