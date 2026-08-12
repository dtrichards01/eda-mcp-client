"""Tests for /api/tools/call using execute_tool wrappers."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from eda_mcp_client.web.app import app


class _FakeClient:
    pass


class TestToolsCallApi(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.auth_patch = patch("eda_mcp_client.web.auth_session.web_auth_enabled", return_value=False)
        self.auth_patch.start()

    def tearDown(self):
        self.auth_patch.stop()

    @patch("eda_mcp_client.web.app.with_client")
    def test_get_eda_cr_uses_execute_tool_not_raw_mcp(self, mock_with_client):
        async def _runner(fn):
            return await fn(_FakeClient())

        mock_with_client.side_effect = _runner

        with patch("eda_mcp_client.web.chat.execute_tool", new_callable=AsyncMock) as mock_exec:
            mock_exec.return_value = {
                "resource_type": "defaultbgppeer",
                "name": "peer-1",
                "kind": "defaultbgppeer",
            }
            resp = self.client.post(
                "/api/tools/call",
                json={
                    "name": "get_eda_cr",
                    "arguments": {"resource_type": "defaultbgppeer", "name": "peer-1"},
                },
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        mock_exec.assert_awaited_once()
        args, _kwargs = mock_exec.await_args
        self.assertEqual(args[1], "get_eda_cr")
        self.assertEqual(args[2]["resource_type"], "defaultbgppeer")
        self.assertEqual(args[2]["name"], "peer-1")

    @patch("eda_mcp_client.web.app.with_client")
    def test_unknown_resource_type_returns_readable_error(self, mock_with_client):
        async def _runner(fn):
            return await fn(_FakeClient())

        mock_with_client.side_effect = _runner

        resp = self.client.post(
            "/api/tools/call",
            json={
                "name": "get_eda_cr",
                "arguments": {"resource_type": "not-a-real-cr", "name": "x"},
            },
        )
        self.assertEqual(resp.status_code, 502, resp.text)
        detail = resp.json().get("detail", "")
        self.assertIn("Unknown resource_type", detail)


if __name__ == "__main__":
    unittest.main()
