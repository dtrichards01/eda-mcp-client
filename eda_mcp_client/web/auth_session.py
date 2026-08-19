"""Browser session auth — human login via EDA Keycloak (OAuth2 authorization code)."""

from __future__ import annotations

import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request, Response

from eda_mcp_client.web.auth_errors import is_session_expired, session_expired_detail
from eda_mcp_client.auth import (
    EdaAuthConfig,
    TokenBundle,
    TokenProvider,
    _jwt_expires_at,
    _normalize_host,
    _request_token,
    _token_url,
    decode_jwt_payload,
    load_auth_config,
)

SESSION_COOKIE = "eda_session"
STATE_TTL_SECONDS = 1800
SESSION_TTL_SECONDS = 86400 * 7


def web_login_mode() -> str:
    """oauth (default) or password (dev only)."""
    mode = os.environ.get("EDA_WEB_LOGIN_MODE", "oauth").strip().lower()
    return mode if mode in {"oauth", "password"} else "oauth"


def web_auth_enabled() -> bool:
    return os.environ.get("EDA_WEB_AUTH", "false").lower() in {"1", "true", "yes"}


def _web_client_id() -> str:
    return os.environ.get("EDA_WEB_CLIENT_ID") or os.environ.get("EDA_MCP_CLIENT_ID") or "eda-mcp"


def _web_client_secret() -> str | None:
    return os.environ.get("EDA_WEB_CLIENT_SECRET") or os.environ.get("EDA_MCP_CLIENT_SECRET")


def _redirect_uri() -> str:
    return os.environ.get("EDA_WEB_REDIRECT_URI", "http://127.0.0.1:8080/api/auth/callback")


def _auth_base(host: str) -> str:
    return f"{_normalize_host(host)}/core/httpproxy/v1/keycloak/realms/eda/protocol/openid-connect"


@dataclass
class UserSession:
    session_id: str
    access_token: str
    refresh_token: str | None
    expires_at: float | None
    username: str
    email: str | None
    groups: list[str]
    created_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)


_sessions: dict[str, UserSession] = {}
_oauth_states: dict[str, float] = {}


def _cleanup() -> None:
    now = time.time()
    for sid, sess in list(_sessions.items()):
        if now - sess.last_seen > SESSION_TTL_SECONDS:
            del _sessions[sid]
    for state, issued in list(_oauth_states.items()):
        if now - issued > STATE_TTL_SECONDS:
            del _oauth_states[state]


def _user_from_token(access_token: str) -> tuple[str, str | None, list[str]]:
    payload = decode_jwt_payload(access_token)
    username = (
        payload.get("preferred_username")
        or payload.get("username")
        or payload.get("sub")
        or "user"
    )
    email = payload.get("email")
    groups: list[str] = []
    if isinstance(payload.get("groups"), list):
        groups = [str(g) for g in payload["groups"]]
    realm = payload.get("realm_access") or {}
    if isinstance(realm.get("roles"), list):
        groups.extend(str(r) for r in realm["roles"])
    return str(username), email, groups


def _session_to_provider(config: EdaAuthConfig, session: UserSession) -> TokenProvider:
  provider = TokenProvider(config)
  provider._bundle = TokenBundle(
      access_token=session.access_token,
      refresh_token=session.refresh_token,
      expires_at=session.expires_at,
  )
  return provider


async def _refresh_session(config: EdaAuthConfig, session: UserSession) -> UserSession:
    if not session.refresh_token:
        return session
    try:
        bundle = await _request_token(
            config,
            {
                "client_id": _web_client_id(),
                "client_secret": _web_client_secret() or "",
                "grant_type": "refresh_token",
                "refresh_token": session.refresh_token,
            },
        )
    except Exception as exc:
        if is_session_expired(exc):
            _sessions.pop(session.session_id, None)
            raise HTTPException(status_code=401, detail=session_expired_detail(exc)) from exc
        raise
    username, email, groups = _user_from_token(bundle.access_token)
    session.access_token = bundle.access_token
    session.refresh_token = bundle.refresh_token or session.refresh_token
    session.expires_at = bundle.expires_at
    session.username = username
    session.email = email
    session.groups = groups
    session.last_seen = time.time()
    _sessions[session.session_id] = session
    return session


def get_session_id(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE)


def get_session(request: Request) -> UserSession | None:
    _cleanup()
    sid = get_session_id(request)
    if not sid:
        return None
    return _sessions.get(sid)


async def resolve_token_provider(request: Request | None = None) -> TokenProvider:
    """Return per-user TokenProvider when web auth + session; else shared service account."""
    from eda_mcp_client.web.request_context import get_request

    if request is None:
        request = get_request()
    if web_auth_enabled():
        session = get_session(request)
        if session is None:
            raise HTTPException(status_code=401, detail="Login required")
        config = load_auth_config()
        provider = _session_to_provider(config, session)
        bundle = provider._bundle
        try:
            if bundle and bundle.expires_at and time.time() >= bundle.expires_at - config.refresh_buffer_seconds:
                session = await _refresh_session(config, session)
                provider = _session_to_provider(config, session)
        except HTTPException:
            raise
        except Exception as exc:
            if is_session_expired(exc):
                _sessions.pop(session.session_id, None)
                raise HTTPException(status_code=401, detail=session_expired_detail(exc)) from exc
            raise
        session.last_seen = time.time()
        return provider
    from eda_mcp_client.auth import get_shared_token_provider

    return get_shared_token_provider()


def session_public_view(session: UserSession | None) -> dict[str, Any] | None:
    if session is None:
        return None
    return {
        "username": session.username,
        "email": session.email,
        "groups": session.groups,
    }


def auth_config_payload(request: Request) -> dict[str, Any]:
    config = load_auth_config()
    session = get_session(request) if web_auth_enabled() else None
    return {
        "auth_enabled": web_auth_enabled(),
        "host": config.host,
        "logged_in": session is not None,
        "user": session_public_view(session),
        "login_url": "/api/auth/login" if web_auth_enabled() else None,
        "login_mode": web_login_mode() if web_auth_enabled() else None,
    }


def build_authorize_url(config: EdaAuthConfig) -> str:
    _cleanup()
    state = secrets.token_urlsafe(24)
    _oauth_states[state] = time.time()
    params = {
        "client_id": _web_client_id(),
        "response_type": "code",
        "scope": "openid profile email",
        "redirect_uri": _redirect_uri(),
        "state": state,
    }
    return f"{_auth_base(config.host)}/auth?{urlencode(params)}"


async def exchange_code(config: EdaAuthConfig, code: str, state: str) -> UserSession:
    _cleanup()
    issued = _oauth_states.get(state)
    if issued is None or time.time() - issued > STATE_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")
    data = {
        "grant_type": "authorization_code",
        "client_id": _web_client_id(),
        "client_secret": _web_client_secret() or "",
        "code": code,
        "redirect_uri": _redirect_uri(),
    }
    try:
        bundle = await _request_token(config, data)
    except httpx.HTTPStatusError as exc:
        body = {}
        try:
            body = exc.response.json()
        except Exception:
            body = {}
        err = str(body.get("error_description") or body.get("error") or exc.response.text or "token exchange failed")
        if exc.response.status_code in {400, 401, 403}:
            raise HTTPException(status_code=401, detail=f"OAuth token exchange failed: {err}") from exc
        raise
    _oauth_states.pop(state, None)
    username, email, groups = _user_from_token(bundle.access_token)
    session = UserSession(
        session_id=uuid.uuid4().hex,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
        expires_at=bundle.expires_at,
        username=username,
        email=email,
        groups=groups,
    )
    _sessions[session.session_id] = session
    return session


async def login_with_password(config: EdaAuthConfig, username: str, password: str) -> UserSession:
    if not _web_client_secret():
        raise HTTPException(status_code=503, detail="EDA_WEB_CLIENT_SECRET not configured")
    try:
        bundle = await _request_token(
            config,
            {
                "client_id": _web_client_id(),
                "client_secret": _web_client_secret() or "",
                "grant_type": "password",
                "scope": "openid profile email",
                "username": username,
                "password": password,
            },
        )
    except httpx.HTTPStatusError as exc:
        # Make bad credentials/client config actionable in the UI instead of 500.
        if exc.response.status_code in {400, 401, 403}:
            raise HTTPException(
                status_code=401,
                detail=(
                    "Password login failed. Verify username/password and ensure "
                    "Keycloak client direct access grants are enabled."
                ),
            ) from exc
        raise
    uname, email, groups = _user_from_token(bundle.access_token)
    session = UserSession(
        session_id=uuid.uuid4().hex,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
        expires_at=bundle.expires_at,
        username=uname,
        email=email,
        groups=groups,
    )
    _sessions[session.session_id] = session
    return session


def attach_session_cookie(response: Response, session: UserSession) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session.session_id,
        httponly=True,
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    sid = get_session_id(request)
    if sid:
        _sessions.pop(sid, None)
    response.delete_cookie(SESSION_COOKIE, path="/")



def get_request_user(request: Request | None = None) -> UserSession | None:
    """Return the logged-in user session for the current (or given) request."""
    if request is None:
        from eda_mcp_client.web.request_context import get_request

        request = get_request()
    if request is None:
        return None
    return get_session(request)
