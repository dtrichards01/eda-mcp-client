"""Per-request context for web auth (avoids threading Request through every handler)."""

from __future__ import annotations

from contextvars import ContextVar

from fastapi import Request

_request: ContextVar[Request | None] = ContextVar("http_request", default=None)


def bind_request(request: Request):
    return _request.set(request)


def reset_request(token) -> None:
    _request.reset(token)


def get_request() -> Request | None:
    return _request.get()
