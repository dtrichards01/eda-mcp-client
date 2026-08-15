#!/usr/bin/env python3
"""Re-verify platform_matrix.py claims against the live lab.

For every matrix entry, run the normal / srl / sros path and report which node
platforms actually returned rows, so the `coverage` verdict can be trusted.

Usage: uv run python scripts/audit_platform_matrix.py [namespace]
Exit code 2 if an observed coverage contradicts the recorded verdict.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path("/home/clab/Projects/eda-mcp-client")
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env", override=True)

NS = sys.argv[1] if len(sys.argv) > 1 else "clab-3-tier-leaf-spine-dcgw"


def rows_of(result):
    sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        for key in ("data", "rows", "results"):
            if isinstance(sc.get(key), list):
                return sc[key]
    content = getattr(result, "content", None)
    if isinstance(content, list):
        for part in content:
            txt = getattr(part, "text", None)
            if isinstance(txt, str) and txt.strip().startswith("["):
                try:
                    return json.loads(txt)
                except Exception:
                    pass
    return []


def node_of(row):
    if not isinstance(row, dict):
        return ""
    for key in (".namespace.node.name", ".node.name", "node.name"):
        val = row.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


async def main() -> None:
    from eda_mcp_client.auth import load_auth_config
    from eda_mcp_client.client import EdaMcpClient
    from eda_mcp_client.web import platform_matrix as pm
    from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace

    client = EdaMcpClient(load_auth_config())
    srl: set[str] = set()
    sros: set[str] = set()
    findings = []
    mismatches = []

    async with client.connect():
        inv = rows_of(
            await client.call_tool(
                "eql",
                {
                    "eql": scope_eql_to_namespace(
                        ".namespace.resources.cr.core_eda_nokia_com.v1.toponode "
                        "fields [name, spec.operatingSystem]",
                        NS,
                    )
                },
            )
        )
        for row in inv:
            name = row.get("name") or ""
            osv = str(((row.get("spec") or {}) if isinstance(row.get("spec"), dict) else {}).get(
                "operatingSystem"
            ) or row.get("spec.operatingSystem") or "").lower()
            if "sros" in osv:
                sros.add(name)
            elif "srl" in osv:
                srl.add(name)
        print(f"inventory: {len(srl)} SRL / {len(sros)} SROS in {NS}")

        async def observe(path: str) -> dict:
            if not path:
                return {"path": "", "rows": 0, "srl": 0, "sros": 0}
            eql = scope_eql_to_namespace(path, NS)
            try:
                rws = rows_of(await client.call_tool("eql", {"eql": f"{eql} limit 400"}))
            except Exception as exc:  # noqa: BLE001
                return {"path": path, "rows": 0, "srl": 0, "sros": 0, "error": repr(exc)[:200]}
            nodes = {node_of(r) for r in rws} - {""}
            return {
                "path": path,
                "rows": len(rws),
                "srl": len(nodes & srl),
                "sros": len(nodes & sros),
            }

        for entry in pm.MATRIX:
            obs = {
                key: await observe(entry.get(key) or "")
                for key in ("normal", "srl", "sros")
            }
            normal = obs["normal"]
            verdict = entry.get("coverage")
            observed = "none"
            if normal["path"]:
                if normal["srl"] and normal["sros"]:
                    observed = "both"
                elif normal["srl"]:
                    observed = "srl_only"
                elif normal["sros"]:
                    observed = "sros_only"
                elif normal["rows"]:
                    # CR / namespace-scoped rows carry no .namespace.node.name
                    observed = "cr_layer"
            ok = (
                verdict == observed
                or (verdict == "cr_layer" and observed in ("cr_layer", "both"))
                or (verdict == "both" and observed in ("both", "cr_layer"))
                or (verdict == "none" and not normal["path"])
            )
            status = "OK  " if ok else "DIFF"
            if not ok:
                mismatches.append((entry["id"], verdict, observed))
            print(
                f"{status} {entry['id']:<24} recorded={verdict:<10} observed={observed:<10} "
                f"normal(rows={normal['rows']},srl={normal['srl']},sros={normal['sros']}) "
                f"srl(rows={obs['srl']['rows']}) sros(rows={obs['sros']['rows']})"
            )
            findings.append({"id": entry["id"], "recorded": verdict, "observed": observed, "observations": obs})

    out = ROOT / "data" / "platform_matrix_audit.json"
    out.write_text(json.dumps({"namespace": NS, "findings": findings}, indent=2) + "\n", encoding="utf-8")
    print("---")
    print(f"entries={len(findings)} mismatches={len(mismatches)} -> {out}")
    for mid, rec, obs in mismatches:
        print(f"  MISMATCH {mid}: recorded={rec} observed={obs}")
    if mismatches:
        sys.exit(2)


asyncio.run(main())
