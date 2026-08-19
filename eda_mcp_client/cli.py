"""Command-line interface for the EDA MCP client."""

from __future__ import annotations

import argparse
from builtins import BaseExceptionGroup
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from mcp import types

from eda_mcp_client.auth import load_auth_config
from eda_mcp_client.client import EdaMcpClient
from eda_mcp_client.transactions import get_transaction_detail, list_transactions


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


def _tool_to_dict(tool: types.Tool) -> dict[str, Any]:
    return {
        "name": tool.name,
        "title": tool.title,
        "description": tool.description,
        "inputSchema": tool.inputSchema,
    }


def _resource_to_dict(resource: types.Resource) -> dict[str, Any]:
    return {
        "uri": str(resource.uri),
        "name": resource.name,
        "title": resource.title,
        "description": resource.description,
        "mimeType": resource.mimeType,
    }


def _template_to_dict(template: types.ResourceTemplate) -> dict[str, Any]:
    return {
        "uriTemplate": template.uriTemplate,
        "name": template.name,
        "title": template.title,
        "description": template.description,
        "mimeType": template.mimeType,
    }


def _prompt_to_dict(prompt: types.Prompt) -> dict[str, Any]:
    return {
        "name": prompt.name,
        "title": prompt.title,
        "description": prompt.description,
        "arguments": [
            {
                "name": arg.name,
                "title": arg.title,
                "description": arg.description,
                "required": arg.required,
            }
            for arg in (prompt.arguments or [])
        ],
    }


def _call_tool_result_to_dict(result: types.CallToolResult) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for block in result.content:
        if isinstance(block, types.TextContent):
            content.append({"type": "text", "text": block.text})
        elif isinstance(block, types.ImageContent):
            content.append(
                {
                    "type": "image",
                    "mimeType": block.mimeType,
                    "dataLength": len(block.data),
                }
            )
        elif isinstance(block, types.EmbeddedResource):
            content.append({"type": "embedded_resource", "resource": str(block.resource)})
        else:
            content.append({"type": type(block).__name__, "value": str(block)})

    return {
        "isError": result.isError,
        "content": content,
        "structuredContent": result.structuredContent,
    }


async def _run(args: argparse.Namespace) -> int:
    client = EdaMcpClient(load_auth_config())

    async with client.connect():
        if args.command == "list-tools":
            tools = await client.list_tools()
            _print_json([_tool_to_dict(tool) for tool in tools])
            return 0

        if args.command == "list-resources":
            resources = await client.list_resources()
            templates = await client.list_resource_templates()
            _print_json(
                {
                    "resources": [_resource_to_dict(r) for r in resources],
                    "templates": [_template_to_dict(t) for t in templates],
                }
            )
            return 0

        if args.command == "list-prompts":
            prompts = await client.list_prompts()
            _print_json([_prompt_to_dict(prompt) for prompt in prompts])
            return 0

        if args.command == "call-tool":
            raw = args.arguments or args.args_json
            arguments = json.loads(raw) if raw else {}
            result = await client.call_tool(args.name, arguments)
            _print_json(_call_tool_result_to_dict(result))
            return 1 if result.isError else 0

        if args.command == "read-resource":
            result = await client.read_resource(args.uri)
            contents: list[dict[str, Any]] = []
            for block in result.contents:
                if isinstance(block, types.TextResourceContents):
                    contents.append(
                        {
                            "uri": str(block.uri),
                            "mimeType": block.mimeType,
                            "text": block.text,
                        }
                    )
                elif isinstance(block, types.BlobResourceContents):
                    contents.append(
                        {
                            "uri": str(block.uri),
                            "mimeType": block.mimeType,
                            "blobLength": len(block.blob),
                        }
                    )
            _print_json(contents)
            return 0

        if args.command in ("list-transactions", "transactions-list"):
            rows, source = await list_transactions(client)
            _print_json({"count": len(rows), "source": source, "transactions": rows})
            return 0

        if args.command in ("get-transaction", "transactions-get"):
            detail = await get_transaction_detail(client, args.transaction_id)
            _print_json(detail)
            return 1 if detail.get("isError") else 0


        if args.command == "monitor":
            from eda_mcp_client.alarm_monitor.cli import _run_monitor

            return await _run_monitor(args)

        if args.command == "get-prompt":
            arguments = json.loads(args.arguments) if args.arguments else {}
            result = await client.get_prompt(args.name, arguments)
            messages = []
            for message in result.messages:
                content = message.content
                if isinstance(content, types.TextContent):
                    messages.append({"role": message.role, "text": content.text})
                else:
                    messages.append({"role": message.role, "content": str(content)})
            _print_json({"description": result.description, "messages": messages})
            return 0

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MCP client for Nokia Event-Driven Automation (EDA)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)


    monitor = subparsers.add_parser("monitor", help="Poll EDA alarms and auto-trigger workflows")
    monitor.add_argument("--config", type=Path, help="Path to alarm monitor YAML/JSON config")
    monitor.add_argument("--interval", type=int, help="Poll interval in seconds")
    monitor.add_argument("--cooldown", type=int, help="Dedupe cooldown in seconds")
    monitor.add_argument("--dry-run", action="store_true", help="Dry-run workflows")
    monitor.add_argument("--once", action="store_true", help="Poll once and exit")
    monitor.add_argument("--print-config", action="store_true", help="Print example config and exit")
    monitor.add_argument("-v", "--verbose", action="store_true")

    subparsers.add_parser("list-tools", help="List registered MCP tools")
    subparsers.add_parser("list-resources", help="List MCP resources and templates")
    subparsers.add_parser("list-prompts", help="List MCP prompt templates")

    subparsers.add_parser(
        "list-transactions",
        help="List all EDA transactions (no ID required)",
    )
    subparsers.add_parser(
        "transactions-list",
        help="Alias for list-transactions",
    )
    txn_get = subparsers.add_parser(
        "get-transaction",
        help="Get execution detail for one transaction ID",
    )
    txn_get.add_argument("transaction_id", type=int, help="Transaction ID, e.g. 4035")
    txn_get_alias = subparsers.add_parser(
        "transactions-get",
        help="Alias for get-transaction",
    )
    txn_get_alias.add_argument("transaction_id", type=int, help="Transaction ID, e.g. 4035")

    call_tool = subparsers.add_parser("call-tool", help="Invoke an MCP tool")
    call_tool.add_argument("name", help="Tool name")
    call_tool.add_argument(
        "args_json",
        nargs="?",
        default=None,
        help='Optional JSON arguments object (or use --arguments)',
    )
    call_tool.add_argument(
        "--arguments",
        help='JSON object of tool arguments, e.g. {"eql": ".namespace.resources"}',
    )

    read_resource = subparsers.add_parser("read-resource", help="Read an MCP resource URI")
    read_resource.add_argument("uri", help="Resource URI")

    get_prompt = subparsers.add_parser("get-prompt", help="Render an MCP prompt")
    get_prompt.add_argument("name", help="Prompt name")
    get_prompt.add_argument("--arguments", help="JSON object of prompt arguments")

    return parser


def main() -> None:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(_run(args)))
    except httpx.HTTPError as exc:
        print(f"HTTP error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except Exception as exc:
        if isinstance(exc, BaseExceptionGroup):
            for sub in exc.exceptions:
                print(f"Error: {sub}", file=sys.stderr)
        else:
            print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
