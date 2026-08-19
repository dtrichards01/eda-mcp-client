"""Normalize MCP tool results into a consistent structured shape."""
from __future__ import annotations

import json
from typing import Any


def to_plain_dict(value: Any) -> dict[str, Any]:
    """Coerce a mapping or Pydantic model to a plain dict (never call .dict() on dict)."""
    if isinstance(value, dict):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump()
    legacy_dict = getattr(value, "dict", None)
    if callable(legacy_dict):
        return legacy_dict()
    raise TypeError(f"Expected mapping, got {type(value).__name__}")


def rows_from_tool_result(result: Any) -> list[dict[str, Any]]:
    """Extract tabular rows from MCP / API tool result payloads."""
    if not isinstance(result, dict):
        return []

    preview = result.get("preview")
    if isinstance(preview, list):
        return [r for r in preview if isinstance(r, dict)]

    structured = normalize_structured_content(
        result.get("structuredContent"),
        result.get("content"),
    )
    if isinstance(structured, dict) and isinstance(structured.get("data"), list):
        return [r for r in structured["data"] if isinstance(r, dict)]

    if isinstance(result.get("transactions"), list):
        return [r for r in result["transactions"] if isinstance(r, dict)]

    return []


def normalize_structured_content(
    structured: Any,
    content: list[dict[str, Any]] | None = None,
) -> Any:
    """Coerce MCP structuredContent into {"data": [...]} when possible."""
    if structured is None and content:
        for block in content:
            if block.get("type") == "text":
                try:
                    structured = json.loads(block.get("text") or "")
                except (json.JSONDecodeError, TypeError):
                    continue
                else:
                    break

    if structured is not None and not isinstance(structured, (dict, list)):
        try:
            structured = to_plain_dict(structured)
        except TypeError:
            pass

    if isinstance(structured, list):
        return {"data": structured}
    if isinstance(structured, dict):
        if isinstance(structured.get("data"), list):
            return structured
        if structured.get("kind"):
            return {"data": [structured]}
    return structured


def tool_result_payload(result) -> dict[str, Any]:
    """Serialize CallToolResult for API responses."""
    content: list[dict[str, Any]] = []
    for block in result.content:
        if hasattr(block, "text"):
            content.append({"type": "text", "text": block.text})
        else:
            content.append({"type": type(block).__name__, "value": str(block)})

    structured = normalize_structured_content(result.structuredContent, content)

    return {
        "isError": result.isError,
        "content": content,
        "structuredContent": structured,
    }