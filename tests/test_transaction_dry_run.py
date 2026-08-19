"""Tests for dryRun in transaction detail formatting."""
from eda_mcp_client.web.formatters import (
    format_tool_display,
    format_transaction_detail_display,
)


def test_format_transaction_detail_display_shows_dry_run():
    detail = {
        "structuredContent": {
            "state": "complete",
            "success": True,
            "dryRun": True,
            "description": "Create fabric test",
        }
    }
    display = format_transaction_detail_display(detail, 42, summary={"username": "admin"})
    assert "**dryRun**: `True`" in display["markdown"]
    assert "validation passed" in display["summary"]


def test_format_transaction_detail_display_dry_run_false():
    detail = {
        "structuredContent": {
            "state": "complete",
            "success": True,
            "dryRun": False,
            "description": "Applied change",
        }
    }
    display = format_transaction_detail_display(detail, 7)
    assert "**dryRun**: `False`" in display["markdown"]
    assert "committed successfully" in display["summary"]


def test_format_tool_display_transaction_list_includes_dry_run():
    result = {
        "transactions": [
            {
                "transactionId": "1",
                "state": "complete",
                "success": True,
                "dryRun": True,
                "username": "u",
                "description": "test",
            }
        ]
    }
    display = format_tool_display("list_eda_transactions", result)
    assert "Dry run" in display["headers"]
    assert display["rows"][0][3] == "True"


def test_format_tool_display_transaction_detail():
    result = {
        "structuredContent": {
            "state": "complete",
            "success": True,
            "dryRun": True,
            "transactionId": 99,
            "description": "dry test",
        }
    }
    display = format_tool_display("get_eda_transaction_detail", result)
    assert display["type"] == "text"
    assert "**dryRun**: `True`" in display["markdown"]
    assert display["title"] == "Transaction 99"
