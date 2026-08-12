"""Unified launcher for the EDA MCP client (web UI and CLI)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from eda_mcp_client.paths import install_root


def load_env() -> None:
    from dotenv import load_dotenv

    # override=True: project .env must win over stale shell exports (OAuth login loops).
    root = install_root()
    for candidate in (root / ".env", Path.cwd() / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=True)
            return
    load_dotenv(override=True)


def run_web(host: str, port: int) -> None:
    import uvicorn

    from eda_mcp_client.web.app import app

    ssl_cert = (os.getenv("EDA_MCP_WEB_SSL_CERT") or "").strip()
    ssl_key = (os.getenv("EDA_MCP_WEB_SSL_KEY") or "").strip()
    kwargs: dict = {"host": host, "port": port, "reload": False}
    if ssl_cert and ssl_key:
        kwargs["ssl_certfile"] = ssl_cert
        kwargs["ssl_keyfile"] = ssl_key
        password = (os.getenv("EDA_MCP_WEB_SSL_KEY_PASSWORD") or "").strip()
        if password:
            kwargs["ssl_keyfile_password"] = password

    # Import app object directly — required for PyInstaller one-file builds.
    uvicorn.run(app, **kwargs)


def run_cli(argv: list[str]) -> None:
    from eda_mcp_client.cli import main as cli_main

    sys.argv = ["eda-mcp", *argv]
    cli_main()


def build_parser() -> argparse.ArgumentParser:
    default_host = os.getenv("EDA_MCP_WEB_HOST", "0.0.0.0")
    default_port = int(os.getenv("EDA_MCP_WEB_PORT", "8080"))

    parser = argparse.ArgumentParser(
        prog="eda-mcp-client",
        description="Nokia EDA MCP client — web UI and CLI in one launcher",
    )
    sub = parser.add_subparsers(dest="command")

    web = sub.add_parser("web", help="Start the FastAPI web UI")
    web.add_argument("--host", default=default_host, help=f"Bind address (default: {default_host})")
    web.add_argument("--port", type=int, default=default_port, help=f"Port (default: {default_port}; use with EDA_MCP_WEB_SSL_* for HTTPS)")

    cli = sub.add_parser("cli", help="Run the MCP CLI (list-tools, call-tool, …)")
    cli.add_argument("args", nargs=argparse.REMAINDER, help="CLI arguments")

    return parser


def main(argv: list[str] | None = None) -> None:
    load_env()
    args = argv if argv is not None else sys.argv[1:]

    if args and args[0] not in {"web", "cli", "-h", "--help"}:
        run_cli(args)
        return

    parser = build_parser()
    ns = parser.parse_args(args)
    if ns.command == "web":
        run_web(ns.host, ns.port)
    elif ns.command == "cli":
        run_cli(ns.args)
    else:
        parser.print_help()
        raise SystemExit(0 if not args else 2)


if __name__ == "__main__":
    main()
