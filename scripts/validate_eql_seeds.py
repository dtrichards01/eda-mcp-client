#!/usr/bin/env python3
"""Sync seed JSON and live-validate aliases + IP-prefix catalog via MCP eql."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path("/home/clab/Projects/eda-mcp-client")
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

NS = "clab-3-tier-leaf-spine-dcgw"


def sync_seeds() -> None:
    from eda_mcp_client.web import eql_aliases, ip_prefix_catalog

    aliases = eql_aliases._seed_entries()
    for p in {eql_aliases.aliases_path(), eql_aliases.package_seed_path(), ROOT / "data" / "eql_aliases.json"}:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"version": 1, "aliases": aliases}, indent=2) + "\n", encoding="utf-8")
        print(f"synced aliases -> {p}")

    trash = eql_aliases.trash_path()
    if not trash.exists():
        trash.write_text(json.dumps({"version": 1, "aliases": []}, indent=2) + "\n", encoding="utf-8")
        print(f"created trash {trash}")

    entries = ip_prefix_catalog._seed_entries()
    for p in {
        ip_prefix_catalog.catalog_path(),
        ip_prefix_catalog.package_seed_path(),
        ROOT / "data" / "ip_prefix_catalog.json",
    }:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"version": 1, "entries": entries}, indent=2) + "\n", encoding="utf-8")
        print(f"synced ipcat -> {p}")


def _row_count(result) -> tuple[int, str]:
    if result is None:
        return 0, "null"
    if getattr(result, "isError", False):
        return 0, "isError"
    sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict) and isinstance(sc.get("data"), list):
        return len(sc["data"]), "structuredContent.data"
    if isinstance(result, dict):
        sc = result.get("structuredContent") or {}
        if isinstance(sc, dict) and isinstance(sc.get("data"), list):
            return len(sc["data"]), "dict.structuredContent"
        if isinstance(result.get("data"), list):
            return len(result["data"]), "dict.data"
    content = getattr(result, "content", None)
    if isinstance(content, list):
        for part in content:
            txt = getattr(part, "text", None) or (part.get("text") if isinstance(part, dict) else None)
            if isinstance(txt, str) and txt.strip().startswith("["):
                try:
                    return len(json.loads(txt)), "content.text"
                except Exception:
                    pass
    return 0, "empty"


async def validate() -> list[dict]:
    from eda_mcp_client.auth import load_auth_config
    from eda_mcp_client.client import EdaMcpClient
    from eda_mcp_client.web.eql_aliases import list_aliases
    from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace
    from eda_mcp_client.web.ip_prefix_catalog import list_entries

    results = []
    client = EdaMcpClient(load_auth_config())

    async with client.connect():
        async def run_one(kind: str, _id: str, title: str, eql: str, flags: dict):
            scoped = scope_eql_to_namespace(eql, NS)
            status = "PASS"
            err = ""
            rows = 0
            try:
                raw = await client.call_tool("eql", {"eql": scoped})
                rows, src = _row_count(raw)
                if getattr(raw, "isError", False):
                    status = "FAIL"
                    err = str(raw)[:300]
                elif flags.get("counter_only"):
                    status = "PASS_COUNTER"
                elif flags.get("note_only"):
                    status = "PASS_NOTE"
                elif rows == 0:
                    status = "WARN_0_ROWS"
            except Exception as exc:  # noqa: BLE001
                status = "FAIL"
                err = str(exc)
            item = {
                "kind": kind,
                "id": _id,
                "title": title,
                "status": status,
                "rows": rows,
                "error": err[:300],
                "eql": scoped[:200],
                **flags,
            }
            results.append(item)
            print(f"{status:12} [{kind}] {_id} rows={rows} {err[:100]}")

        for a in list_aliases(include_disabled=True):
            flags = {
                "counter_only": bool(a.get("counter_only")) or "COUNTER-ONLY" in (a.get("description") or "").upper(),
                "note_only": bool(a.get("note_only")) or (a.get("description") or "").upper().startswith("NOTE:"),
                "cli_only": bool(a.get("cli_only")),
                "enabled": a.get("enabled", True),
            }
            await run_one("alias", a["id"], a.get("alias") or a["id"], a["eql"], flags)

        for e in list_entries(include_disabled=True):
            flags = {
                "counter_only": bool(e.get("counter_only")),
                "note_only": bool(e.get("note_only")),
                "cli_only": bool(e.get("cli_only")),
                "enabled": e.get("enabled", True),
            }
            await run_one("ipcat", e["id"], e.get("title") or e["id"], e["eql"], flags)

    return results


def main() -> None:
    sync_seeds()
    results = asyncio.run(validate())
    out = ROOT / "data" / "eql_validation_results.json"
    out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    fails = [r for r in results if r["status"] == "FAIL"]
    warns = [r for r in results if r["status"].startswith("WARN")]
    print("---")
    print(f"total={len(results)} fail={len(fails)} warn0={len(warns)} counter={[r['id'] for r in results if r['status']=='PASS_COUNTER']}")
    print(f"wrote {out}")
    if fails:
        sys.exit(2)


if __name__ == "__main__":
    main()
