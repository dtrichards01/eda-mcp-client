"""Authentication helpers for the Nokia EDA MCP server."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class EdaAuthConfig:
    host: str
    token: str | None = None
    refresh_token: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    username: str | None = None
    password: str | None = None
    verify_ssl: bool = True
    refresh_buffer_seconds: float = 60.0


@dataclass
class TokenBundle:
    access_token: str
    refresh_token: str | None = None
    expires_at: float | None = None


def _normalize_host(host: str) -> str:
    return host.rstrip("/")


def _token_url(host: str) -> str:
    return (
        f"{host}/core/httpproxy/v1/keycloak/realms/eda/"
        "protocol/openid-connect/token"
    )


def decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode JWT payload without signature verification (claims for display/RBAC)."""
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(payload_b64))
    except (IndexError, ValueError, json.JSONDecodeError):
        return {}


def _jwt_expires_at(token: str) -> float | None:
    """Read exp from a JWT without verifying the signature."""
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = payload.get("exp")
        return float(exp) if exp is not None else None
    except (IndexError, ValueError, TypeError, json.JSONDecodeError):
        return None


def load_auth_config() -> EdaAuthConfig:
    """Load auth settings from environment variables."""
    host = os.environ.get("EDA_HOST", "https://localhost:9443")
    verify_ssl = os.environ.get("EDA_VERIFY_SSL", "false").lower() in {
        "1",
        "true",
        "yes",
    }
    buffer_raw = os.environ.get("EDA_TOKEN_REFRESH_BUFFER_SECONDS", "60")
    try:
        refresh_buffer_seconds = float(buffer_raw)
    except ValueError:
        refresh_buffer_seconds = 60.0

    return EdaAuthConfig(
        host=_normalize_host(host),
        token=os.environ.get("EDA_TOKEN"),
        refresh_token=os.environ.get("EDA_REFRESH_TOKEN"),
        client_id=os.environ.get("EDA_MCP_CLIENT_ID"),
        client_secret=os.environ.get("EDA_MCP_CLIENT_SECRET"),
        username=os.environ.get("EDA_MCP_USER"),
        password=os.environ.get("EDA_MCP_PASS"),
        verify_ssl=verify_ssl,
        refresh_buffer_seconds=refresh_buffer_seconds,
    )


def _password_grant_fields(config: EdaAuthConfig) -> dict[str, str]:
    missing = [
        name
        for name, value in {
            "EDA_MCP_CLIENT_ID": config.client_id,
            "EDA_MCP_CLIENT_SECRET": config.client_secret,
            "EDA_MCP_USER": config.username,
            "EDA_MCP_PASS": config.password,
        }.items()
        if not value
    ]
    if missing:
        raise ValueError(
            "Password grant requires: "
            + ", ".join(missing)
            + ". Set them for auto-refresh instead of a short-lived EDA_TOKEN."
        )
    return {
        "client_id": config.client_id or "",
        "client_secret": config.client_secret or "",
        "grant_type": "password",
        "scope": "openid",
        "username": config.username or "",
        "password": config.password or "",
    }


async def _request_token(config: EdaAuthConfig, data: dict[str, str]) -> TokenBundle:
    async with httpx.AsyncClient(verify=config.verify_ssl) as client:
        response = await client.post(
            _token_url(config.host),
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response.raise_for_status()
        payload = response.json()
        access_token = payload.get("access_token")
        if not access_token:
            raise RuntimeError(f"Token response missing access_token: {payload}")
        return TokenBundle(
            access_token=access_token,
            refresh_token=payload.get("refresh_token"),
            expires_at=_jwt_expires_at(access_token),
        )


_shared_provider: "TokenProvider | None" = None


def get_shared_token_provider(config: EdaAuthConfig | None = None) -> "TokenProvider":
    """Process-wide token cache so dry-run and confirm reuse refreshed credentials."""
    global _shared_provider
    if _shared_provider is None:
        _shared_provider = TokenProvider(config)
    return _shared_provider


def reset_shared_token_provider() -> None:
    """Clear cached tokens (e.g. after credential rotation)."""
    global _shared_provider
    _shared_provider = None


class TokenProvider:
    """Acquire and auto-refresh EDA bearer tokens via Keycloak."""

    def __init__(self, config: EdaAuthConfig | None = None) -> None:
        self._config = config or load_auth_config()
        self._bundle: TokenBundle | None = None
        self._lock = asyncio.Lock()

    @property
    def can_refresh(self) -> bool:
        config = self._config
        if self._bundle and self._bundle.refresh_token:
            return bool(config.client_id and config.client_secret)
        if config.refresh_token and config.client_id and config.client_secret:
            return True
        return bool(
            config.client_id
            and config.client_secret
            and config.username
            and config.password
        )

    def _is_expired(self, bundle: TokenBundle) -> bool:
        if bundle.expires_at is None:
            return True
        return time.time() >= bundle.expires_at - self._config.refresh_buffer_seconds

    async def _password_grant(self) -> TokenBundle:
        return await _request_token(self._config, _password_grant_fields(self._config))

    async def _refresh_grant(self, refresh_token: str) -> TokenBundle:
        if not self._config.client_id or not self._config.client_secret:
            raise ValueError(
                "Refresh grant requires EDA_MCP_CLIENT_ID and EDA_MCP_CLIENT_SECRET."
            )
        return await _request_token(
            self._config,
            {
                "client_id": self._config.client_id,
                "client_secret": self._config.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )

    async def _refresh_locked(self) -> TokenBundle:
        bundle = self._bundle
        if bundle and not self._is_expired(bundle):
            return bundle

        refresh_token = (bundle.refresh_token if bundle else None) or self._config.refresh_token
        if refresh_token:
            try:
                bundle = await self._refresh_grant(refresh_token)
                self._bundle = bundle
                return bundle
            except httpx.HTTPStatusError as exc:
                self._bundle = None
                if exc.response.status_code in (400, 401):
                    url = str(exc.request.url).lower()
                    if "keycloak" in url or "openid-connect/token" in url:
                        raise ValueError(
                            "Session expired. Please sign in again."
                        ) from exc
                    if exc.response.status_code == 401:
                        raise ValueError(
                            "EDA Keycloak rejected the refresh token (401 Unauthorized). "
                            "Update EDA credentials in .env (password grant or a fresh EDA_TOKEN) "
                            "and restart eda-mcp-web."
                        ) from exc
            except httpx.HTTPError:
                self._bundle = None

        if self._config.client_id and self._config.username and self._config.password:
            bundle = await self._password_grant()
            self._bundle = bundle
            return bundle

        if self._config.token:
            bundle = TokenBundle(
                access_token=self._config.token,
                refresh_token=self._config.refresh_token,
                expires_at=_jwt_expires_at(self._config.token),
            )
            if self._is_expired(bundle):
                raise ValueError(
                    "EDA_TOKEN is expired and could not be refreshed. "
                    "Set EDA_MCP_USER/EDA_MCP_PASS for auto-refresh, or obtain a new EDA_TOKEN, "
                    "then restart eda-mcp-web."
                )
            self._bundle = bundle
            return bundle

        raise ValueError(
            "No valid EDA credentials. Use Keycloak password grant env vars for auto-refresh, "
            "or set a fresh EDA_TOKEN, then restart eda-mcp-web."
        )

    async def get_access_token(self) -> str:
        async with self._lock:
            bundle = await self._refresh_locked()
            if self._is_expired(bundle):
                bundle = await self._refresh_locked()
            return bundle.access_token


class BearerAuth(httpx.Auth):
    """httpx auth hook that injects a fresh bearer token on every request."""

    def __init__(self, provider: TokenProvider) -> None:
        self._provider = provider

    async def async_auth_flow(self, request: httpx.Request):
        token = await self._provider.get_access_token()
        request.headers["Authorization"] = f"Bearer {token}"
        yield request


async def acquire_token(config: EdaAuthConfig | None = None) -> tuple[str, EdaAuthConfig]:
    """Return a bearer token and the resolved auth config."""
    provider = TokenProvider(config)
    token = await provider.get_access_token()
    return token, provider._config


def create_http_client(config: EdaAuthConfig, provider: TokenProvider) -> httpx.AsyncClient:
    """Build an httpx client that auto-refreshes bearer tokens."""
    return httpx.AsyncClient(
        auth=BearerAuth(provider),
        verify=config.verify_ssl,
        timeout=httpx.Timeout(60.0),
    )
