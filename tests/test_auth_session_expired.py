"""Session-expired detection."""
import httpx
from fastapi import HTTPException

from eda_mcp_client.web.auth_errors import (
    is_keycloak_token_error,
    is_session_expired,
    session_expired_detail,
)


def test_keycloak_400_is_session_expired():
    class FakeReq:
        url = "https://localhost:9443/core/httpproxy/v1/keycloak/realms/eda/protocol/openid-connect/token"

    class FakeResp:
        status_code = 400

    class FakeExc(Exception):
        request = FakeReq()
        response = FakeResp()

    assert is_keycloak_token_error(FakeExc())
    assert is_session_expired(FakeExc())


def test_session_expired_message():
    assert "sign in" in session_expired_detail().lower()


def test_http_exception_session_expired():
    exc = HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    assert is_session_expired(exc)


def test_value_error_from_token_provider():
    cause = httpx.HTTPStatusError(
        "bad",
        request=httpx.Request("POST", "https://host/keycloak/realms/eda/protocol/openid-connect/token"),
        response=httpx.Response(400),
    )
    exc = ValueError("Session expired. Please sign in again.")
    exc.__cause__ = cause
    assert is_session_expired(exc)
