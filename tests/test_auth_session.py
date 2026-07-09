"""Tests for web session auth helpers."""

import os
import unittest
from unittest.mock import patch

from eda_mcp_client.auth import decode_jwt_payload
from eda_mcp_client.web.auth_session import web_auth_enabled, _user_from_token


class TestAuthSession(unittest.TestCase):
    def test_web_auth_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EDA_WEB_AUTH", None)
            self.assertFalse(web_auth_enabled())

    def test_decode_jwt_payload_empty_on_garbage(self):
        self.assertEqual(decode_jwt_payload("not-a-jwt"), {})

    def test_user_from_token_preferred_username(self):
        import base64
        import json

        payload = {"preferred_username": "alice", "email": "a@b.com", "groups": ["eda-admins"]}
        b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        token = f"hdr.{b64}.sig"
        username, email, groups = _user_from_token(token)
        self.assertEqual(username, "alice")
        self.assertEqual(email, "a@b.com")
        self.assertIn("eda-admins", groups)


if __name__ == "__main__":
    unittest.main()
