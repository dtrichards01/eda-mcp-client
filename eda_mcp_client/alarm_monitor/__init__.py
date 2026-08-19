"""Alarm-triggered workflow automation for EDA."""

from eda_mcp_client.alarm_monitor.config import load_monitor_config
from eda_mcp_client.alarm_monitor.monitor import AlarmMonitor

__all__ = ["AlarmMonitor", "load_monitor_config"]
