"""Curated local documentation resources backed by read_eda_docs."""

from __future__ import annotations

from typing import Any

# Bundled doc topics — fetched live from docs.eda.dev/26.4 via eda_docs.py
LOCAL_DOC_RESOURCES: tuple[dict[str, str], ...] = (
    {
        "uri": "local://docs/user-guide",
        "name": "user-guide",
        "title": "EDA User Guide",
        "description": "Core GUI, resources, and platform overview",
        "topic": "user-guide",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/administration",
        "name": "administration",
        "title": "EDA Administration Guide",
        "description": "Platform start/stop, maintenance (edactl platform)",
        "topic": "administration",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/backup-and-restore",
        "name": "backup-and-restore",
        "title": "Backup and Restore",
        "description": "edactl platform backup/restore procedures",
        "topic": "backup-and-restore",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/eql",
        "name": "eql",
        "title": "EDA Query Language (EQL)",
        "description": "EQL syntax, views, and query patterns",
        "topic": "eql",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/resources",
        "name": "resources",
        "title": "EDA Resources (KRM)",
        "description": "Custom resources, namespaces, and resource model",
        "topic": "resources",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/transactions",
        "name": "transactions",
        "title": "Transactions",
        "description": "Transaction pipeline, dry-run, and apply",
        "topic": "transactions",
        "mimeType": "text/markdown",
    },
    {
        "uri": "local://docs/workflows",
        "name": "workflows",
        "title": "Workflows",
        "description": "Workflow definitions and execution",
        "topic": "workflows",
        "mimeType": "text/markdown",
    },
)


def list_local_resources() -> list[dict[str, Any]]:
    return [dict(r) for r in LOCAL_DOC_RESOURCES]


def topic_from_uri(uri: str) -> str | None:
    """Map local://docs/<topic> or eda://docs/<name> to a docs topic key."""
    raw = (uri or "").strip()
    if raw.startswith("local://docs/"):
        return raw.removeprefix("local://docs/").strip("/") or "user-guide"
    if raw.startswith("eda://docs/"):
        slug = raw.removeprefix("eda://docs/").strip("/")
        if slug in ("eda-user-guide", "user-guide"):
            return "user-guide"
        return slug.split("/")[0] or "user-guide"
    return None
