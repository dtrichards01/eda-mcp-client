"""YAML/JSON configuration for the alarm monitor."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from eda_mcp_client.alarm_monitor.mappings import AlarmWorkflowRule, DEFAULT_ALARM_WORKFLOW_RULES
from eda_mcp_client.paths import install_root


@dataclass
class MonitorConfig:
    poll_interval_seconds: int = 60
    cooldown_seconds: int = 300
    dry_run: bool = False
    enabled: bool = True
    state_db: str | None = None
    rules: list[AlarmWorkflowRule] = field(default_factory=lambda: list(DEFAULT_ALARM_WORKFLOW_RULES))

    def state_path(self) -> Path:
        if self.state_db:
            return Path(self.state_db).expanduser()
        return install_root() / "data" / "alarm_monitor.db"


def _rule_from_dict(data: dict[str, Any]) -> AlarmWorkflowRule:
    return AlarmWorkflowRule(
        alarm_pattern=str(data.get("alarm_pattern") or ".*"),
        workflow=str(data.get("workflow") or ""),
        severity=[str(s) for s in (data.get("severity") or [])],
        resource_pattern=data.get("resource_pattern"),
        namespace=data.get("namespace"),
        workflow_args=dict(data.get("workflow_args") or {}),
        enabled=bool(data.get("enabled", True)),
        description=str(data.get("description") or ""),
    )


def load_monitor_config(path: Path | str | None = None) -> MonitorConfig:
    if path is None:
        path = install_root() / "data" / "alarm_monitor.yaml"
    cfg_path = Path(path).expanduser()
    if not cfg_path.exists():
        return MonitorConfig()

    text = cfg_path.read_text(encoding="utf-8")
    if cfg_path.suffix.lower() == ".json":
        raw = json.loads(text)
    else:
        raw = yaml.safe_load(text) or {}

    rules_raw = raw.get("rules")
    rules = (
        [_rule_from_dict(r) for r in rules_raw]
        if isinstance(rules_raw, list) and rules_raw
        else list(DEFAULT_ALARM_WORKFLOW_RULES)
    )
    return MonitorConfig(
        poll_interval_seconds=int(raw.get("poll_interval_seconds", 60)),
        cooldown_seconds=int(raw.get("cooldown_seconds", 300)),
        dry_run=bool(raw.get("dry_run", False)),
        enabled=bool(raw.get("enabled", True)),
        state_db=raw.get("state_db"),
        rules=rules,
    )


def default_config_example() -> dict[str, Any]:
    return {
        "poll_interval_seconds": 60,
        "cooldown_seconds": 300,
        "dry_run": False,
        "enabled": True,
        "rules": [
            {
                "alarm_pattern": "BGP.*Down",
                "workflow": "checkdefaultbgppeers",
                "severity": ["critical", "major"],
            },
            {
                "alarm_pattern": "Interface.*",
                "workflow": "checkinterfaces",
            },
        ],
    }
