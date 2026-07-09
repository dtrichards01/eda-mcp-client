"""Resolve install, bundle, and static paths (dev tree vs PyInstaller binary)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def install_root() -> Path:
    """Directory for .env and user data — next to the executable when frozen."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    env_home = os.environ.get("EDA_MCP_CLIENT_HOME")
    if env_home:
        return Path(env_home).resolve()
    return Path(__file__).resolve().parent.parent


def bundle_root() -> Path:
    """Extracted bundle root when frozen; project root in dev."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return Path(__file__).resolve().parent.parent


def static_dir() -> Path:
    return bundle_root() / "eda_mcp_client" / "web" / "static"
