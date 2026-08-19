"""Auth/session error helpers."""
from __future__ import annotations

import httpx
from fastapi import HTTPException

SESSION_EXPIRED_MESSAGE = "Session expired. Please sign in again."


def _iter_exception_chain(exc: BaseException | None):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def is_keycloak_token_error(exc: BaseException) -> bool:
    for item in _iter_exception_chain(exc):
        response = getattr(item, "response", None)
        request = getattr(item, "request", None)
        if response is not None and request is not None:
            status = getattr(response, "status_code", None)
            if status in (400, 401):
                url = str(getattr(request, "url", "")).lower()
                if "keycloak" in url or "openid-connect/token" in url:
                    return True
        if isinstance(item, httpx.HTTPStatusError):
            if item.response.status_code not in (400, 401):
                continue
            url = str(item.request.url).lower()
            if "keycloak" in url or "openid-connect/token" in url:
                return True
        text = str(item).lower()
        if ("keycloak" in text or "openid-connect/token" in text) and (
            "400" in text
            or "401" in text
            or "bad request" in text
            or "unauthorized" in text
        ):
            return True
    return False


def is_session_expired(exc: BaseException) -> bool:
    for item in _iter_exception_chain(exc):
        if isinstance(item, HTTPException) and item.status_code == 401:
            detail = item.detail
            if isinstance(detail, str) and (
                "session expired" in detail.lower() or "sign in" in detail.lower()
            ):
                return True
            if detail == "Login required":
                return False
        if isinstance(item, ValueError):
            text = str(item).lower()
            if "session expired" in text or "sign in again" in text:
                return True
    return is_keycloak_token_error(exc)


def session_expired_detail(_exc: BaseException | None = None) -> str:
    return SESSION_EXPIRED_MESSAGE
