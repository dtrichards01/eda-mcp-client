"""Async alarm polling and automatic workflow triggering."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from eda_mcp_client.alarm_monitor.config import MonitorConfig
from eda_mcp_client.alarm_monitor.mappings import match_alarm_to_rules, normalize_alarm
from eda_mcp_client.alarm_monitor.state import TriggerStore
from eda_mcp_client.alarm_monitor.tools import (
    fetch_active_alarms,
    tool_trigger_workflow_for_alarm,
)

logger = logging.getLogger(__name__)

ExecuteFn = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]


@dataclass
class MonitorStatus:
    running: bool = False
    last_poll_at: float | None = None
    last_poll_count: int = 0
    last_trigger_count: int = 0
    last_error: str | None = None
    poll_cycles: int = 0
    recent_triggers: list[dict[str, Any]] = field(default_factory=list)


class AlarmMonitor:
    def __init__(
        self,
        execute: ExecuteFn,
        client: Any,
        config: MonitorConfig | None = None,
        store: TriggerStore | None = None,
    ) -> None:
        self.execute = execute
        self.client = client
        self.config = config or MonitorConfig()
        self.store = store or TriggerStore(self.config.state_path())
        self.status = MonitorStatus()
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def poll_once(self) -> dict[str, Any]:
        if not self.config.enabled:
            return {"ok": True, "skipped": True, "reason": "monitor disabled"}

        triggered: list[dict[str, Any]] = []
        errors: list[str] = []
        try:
            alarms_raw = await fetch_active_alarms(self.execute, self.client)
            alarms = [normalize_alarm(a) for a in alarms_raw]
            self.status.last_poll_count = len(alarms)
            for alarm in alarms:
                rules = match_alarm_to_rules(alarm, self.config.rules)
                for rule in rules:
                    result = await tool_trigger_workflow_for_alarm(
                        self.execute,
                        self.client,
                        alarm=alarm,
                        workflow=rule.workflow,
                        dry_run=self.config.dry_run,
                        cooldown_seconds=self.config.cooldown_seconds,
                        store=self.store,
                        rules=self.config.rules,
                    )
                    if result.get("skipped"):
                        continue
                    if result.get("ok") or result.get("error"):
                        triggered.append(result)
                    if not result.get("ok") and result.get("error"):
                        errors.append(str(result["error"]))
        except Exception as exc:  # noqa: BLE001
            self.status.last_error = str(exc)
            logger.exception("Alarm monitor poll failed")
            return {"ok": False, "error": str(exc)}

        self.status.last_poll_at = time.time()
        self.status.last_trigger_count = len(triggered)
        self.status.poll_cycles += 1
        self.status.last_error = errors[0] if errors else None
        self.status.recent_triggers = self.store.recent_triggers(20)
        return {
            "ok": True,
            "alarms": self.status.last_poll_count,
            "triggered": len(triggered),
            "results": triggered,
            "errors": errors,
        }

    async def run_loop(self) -> None:
        self.status.running = True
        self._stop.clear()
        logger.info(
            "Alarm monitor started (interval=%ss, cooldown=%ss, dry_run=%s)",
            self.config.poll_interval_seconds,
            self.config.cooldown_seconds,
            self.config.dry_run,
        )
        try:
            while not self._stop.is_set():
                await self.poll_once()
                try:
                    await asyncio.wait_for(
                        self._stop.wait(),
                        timeout=self.config.poll_interval_seconds,
                    )
                except asyncio.TimeoutError:
                    continue
        finally:
            self.status.running = False
            logger.info("Alarm monitor stopped")

    def start_background(self) -> asyncio.Task:
        if self._task and not self._task.done():
            return self._task
        self._task = asyncio.create_task(self.run_loop(), name="eda-alarm-monitor")
        return self._task

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task

    def status_dict(self) -> dict[str, Any]:
        store_summary = self.store.status_summary()
        return {
            "running": self.status.running,
            "enabled": self.config.enabled,
            "poll_interval_seconds": self.config.poll_interval_seconds,
            "cooldown_seconds": self.config.cooldown_seconds,
            "dry_run": self.config.dry_run,
            "last_poll_at": self.status.last_poll_at,
            "last_poll_count": self.status.last_poll_count,
            "last_trigger_count": self.status.last_trigger_count,
            "poll_cycles": self.status.poll_cycles,
            "last_error": self.status.last_error,
            "store": store_summary,
            "recent_triggers": self.status.recent_triggers or self.store.recent_triggers(20),
        }
