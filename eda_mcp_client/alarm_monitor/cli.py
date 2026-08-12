"""CLI entry point for the alarm monitor."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
from pathlib import Path

from dotenv import load_dotenv

from eda_mcp_client.auth import load_auth_config
from eda_mcp_client.client import EdaMcpClient
from eda_mcp_client.alarm_monitor.config import default_config_example, load_monitor_config
from eda_mcp_client.alarm_monitor.monitor import AlarmMonitor
from eda_mcp_client.web.chat import execute_tool


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def _run_monitor(args: argparse.Namespace) -> int:
    config = load_monitor_config(args.config)
    if args.interval is not None:
        config.poll_interval_seconds = args.interval
    if args.cooldown is not None:
        config.cooldown_seconds = args.cooldown
    if args.dry_run:
        config.dry_run = True

    client = EdaMcpClient(load_auth_config())

    async def _execute(c, tool_name: str, tool_args: dict):
        return await execute_tool(c, tool_name, tool_args)

    async with client.connect():
        monitor = AlarmMonitor(_execute, client, config=config)
        if args.once:
            result = await monitor.poll_once()
            print(json.dumps(result, indent=2, default=str))
            return 0 if result.get("ok") else 1

        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()

        def _handle_signal() -> None:
            stop_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _handle_signal)
            except NotImplementedError:
                pass

        task = monitor.start_background()
        await stop_event.wait()
        await monitor.stop()
        await task
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EDA alarm monitor ? auto-trigger diagnostic workflows")
    parser.add_argument("--config", type=Path, help="Path to alarm monitor YAML/JSON config")
    parser.add_argument("--interval", type=int, help="Poll interval in seconds")
    parser.add_argument("--cooldown", type=int, help="Dedupe cooldown in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Dry-run workflows (no apply)")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--print-config", action="store_true", help="Print example config and exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main() -> None:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()
    if args.print_config:
        import yaml

        print(yaml.safe_dump(default_config_example(), sort_keys=False))
        raise SystemExit(0)
    _setup_logging(args.verbose)
    try:
        raise SystemExit(asyncio.run(_run_monitor(args)))
    except KeyboardInterrupt:
        raise SystemExit(0) from None
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
