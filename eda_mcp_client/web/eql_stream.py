"""Live EQL streaming over EDA's native `/events` WebSocket.

EDA exposes a generic push channel for *any* EQL query (not just alarms):

    WSS  {host}/events                          -> server assigns an `eventclient` id
    GET  {host}/core/query/v1/eql               -> register `stream` + `query` for that client
         ?eventclient=<id>&stream=<name>&query=<eql>
    WS   {"type": "next", "stream": "<name>"}   -> flow control; pull the next batch

The server replies with `{type: "update", stream, msg: {op: [...], progress: {...}}}`
where `op[]` carries `insert_or_modify.rows[{id, data}]` and `delete.ids[]`, and
`progress.sync_complete` marks the end of the initial snapshot. Deltas continue to
arrive after sync whenever underlying state changes.

Patterns reused from `eda-alarm-watch`: password/session bearer auth with renewal,
re-register after every reconnect (the eventclient id changes), `next` keepalive,
staleness-based reconnect, and a row-id cache so `delete` ops (which carry ids only)
can be resolved back to rows.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import ssl
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx
import websockets

from eda_mcp_client.auth import TokenProvider, _jwt_expires_at, load_auth_config

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


# Coalesce window: volatile paths (interface statistics/traffic-rate) push thousands
# of row updates per minute, so never render per message.
EMIT_INTERVAL_MS = _env_int("EDA_STREAM_EMIT_INTERVAL_MS", 750)
MAX_ROWS = _env_int("EDA_STREAM_MAX_ROWS", 2000)
KEEPALIVE_SEC = _env_float("EDA_STREAM_KEEPALIVE_SEC", 30.0)
STALE_SEC = _env_float("EDA_STREAM_STALE_SEC", 300.0)
RECONNECT_DELAY_MS = _env_int("EDA_WS_RECONNECT_DELAY_MS", 2000)
NEXT_INTERVAL_MS = _env_int("EDA_STREAM_NEXT_INTERVAL_MS", 25)
POLL_DEFAULT_MS = _env_int("EDA_POLL_DEFAULT_MS", 8000)
POLL_MIN_MS = 2000


def _ssl_context(verify: bool) -> ssl.SSLContext | bool:
    if verify:
        return True
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _ws_url(host: str) -> str:
    base = host.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://") :] + "/events"
    if base.startswith("http://"):
        return "ws://" + base[len("http://") :] + "/events"
    return "wss://" + base + "/events"


def _iter_ops(msg: dict[str, Any]) -> list[dict[str, Any]]:
    ops = msg.get("op")
    if ops is None:
        ops = msg.get("ops")
    return ops if isinstance(ops, list) else []


def _insert_or_modify(op: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("insert_or_modify", "insertOrModify"):
        val = op.get(key)
        if isinstance(val, dict):
            return val
    return None


def _op_rows(iom: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("rows", "row"):
        val = iom.get(key)
        if isinstance(val, list):
            return val
    return []


def _delete_ids(op: dict[str, Any]) -> list[str]:
    delete = op.get("delete") or op.get("Delete")
    if not isinstance(delete, dict):
        return []
    for key in ("ids", "id", "row_ids", "rowIds"):
        val = delete.get(key)
        if isinstance(val, list):
            return [str(v) for v in val]
        if val is not None:
            return [str(val)]
    return []


def _row_signature(data: dict[str, Any]) -> str:
    try:
        return json.dumps(data, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(sorted(data.items(), key=lambda kv: kv[0]))


@dataclass
class _RowCache:
    """Row-id keyed cache with change tracking between emits."""

    rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    signatures: dict[str, str] = field(default_factory=dict)
    added: set[str] = field(default_factory=set)
    changed: set[str] = field(default_factory=set)
    removed: dict[str, dict[str, Any]] = field(default_factory=dict)
    truncated: bool = False

    def upsert(self, row_id: str, data: dict[str, Any]) -> None:
        sig = _row_signature(data)
        if row_id in self.rows:
            if self.signatures.get(row_id) != sig:
                self.changed.add(row_id)
        else:
            if len(self.rows) >= MAX_ROWS:
                self.truncated = True
                return
            self.added.add(row_id)
        # A row re-added after a delete in the same window is a change, not a removal.
        self.removed.pop(row_id, None)
        self.rows[row_id] = data
        self.signatures[row_id] = sig

    def delete(self, row_id: str) -> None:
        data = self.rows.pop(row_id, None)
        self.signatures.pop(row_id, None)
        self.added.discard(row_id)
        self.changed.discard(row_id)
        if data is not None:
            self.removed[row_id] = data

    def reset(self) -> None:
        self.rows.clear()
        self.signatures.clear()
        self.added.clear()
        self.changed.clear()
        self.removed.clear()
        self.truncated = False

    def clear_marks(self) -> None:
        self.added.clear()
        self.changed.clear()
        self.removed.clear()

    def has_marks(self) -> bool:
        return bool(self.added or self.changed or self.removed)

    def snapshot(self) -> tuple[list[dict[str, Any]], list[str], list[str]]:
        """Rows in stable id order, plus aligned row ids and per-row change flags.

        Removed rows are appended once (flagged `removed`) so a deletion is visible
        for one render cycle instead of silently vanishing.
        """

        def sort_key(rid: str) -> tuple[int, Any]:
            try:
                return (0, int(rid))
            except (TypeError, ValueError):
                return (1, rid)

        ids = sorted(self.rows.keys(), key=sort_key)
        data = [self.rows[i] for i in ids]
        flags = ["added" if i in self.added else "changed" if i in self.changed else "" for i in ids]
        for rid in sorted(self.removed.keys(), key=sort_key):
            ids.append(rid)
            data.append(self.removed[rid])
            flags.append("removed")
        return data, ids, flags


class EqlLiveStream:
    """One live EQL subscription: native `/events` stream with polling fallback."""

    def __init__(
        self,
        eql: str,
        *,
        provider: TokenProvider,
        emit: EventCallback,
        mode: str = "auto",
        poll_interval_ms: int | None = None,
        single_shot: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._eql = eql
        self._provider = provider
        self._emit = emit
        self._mode = mode if mode in {"auto", "stream", "poll"} else "auto"
        self._poll_interval_ms = max(int(poll_interval_ms or POLL_DEFAULT_MS), POLL_MIN_MS)
        self._single_shot = single_shot
        self._config = load_auth_config()
        self._stream_name = f"eqltab-{uuid.uuid4().hex[:12]}"
        self._cache = _RowCache()
        self._stop = asyncio.Event()
        self._last_emit = 0.0
        self._last_activity = time.monotonic()
        self._synced = False
        self._ever_synced = False
        self._baseline_rows: int | None = None
        self._transport = "starting"

    # ---------------------------------------------------------------- lifecycle

    async def run(self) -> None:
        try:
            if self._mode == "poll":
                await self._run_poll("Polling mode requested")
                return
            await self._run_stream()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await self._safe_emit({"type": "error", "message": str(exc)[:500]})

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ helpers

    async def _safe_emit(self, payload: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await self._emit(payload)

    async def _status(self, state: str, detail: str = "") -> None:
        await self._safe_emit(
            {
                "type": "status",
                "state": state,
                "detail": detail,
                "transport": self._transport,
                "stream": self._stream_name,
                "poll_interval_ms": self._poll_interval_ms,
            }
        )

    async def _emit_snapshot(self, *, reason: str = "update", mark: bool = True) -> None:
        # The first snapshot after (re)sync is a baseline, not a change — highlighting
        # every row there would flash the whole table on connect.
        if not mark:
            self._cache.clear_marks()
        data, row_ids, flags = self._cache.snapshot()
        counts = {
            "added": len(self._cache.added),
            "changed": len(self._cache.changed),
            "removed": len(self._cache.removed),
        }
        await self._safe_emit(
            {
                "type": "snapshot",
                "reason": reason,
                "transport": self._transport,
                "eql": self._eql,
                # Same shape the single-shot MCP path returns, so the existing
                # /api/tools/format renderer shows all fields identically.
                "result": {"structuredContent": {"data": data}, "eql": self._eql},
                "row_ids": row_ids,
                "row_flags": flags,
                "counts": counts,
                "row_count": len(data),
                "truncated": self._cache.truncated,
                "max_rows": MAX_ROWS,
                "synced": self._synced,
                "ts": time.time(),
            }
        )
        self._cache.clear_marks()
        self._last_emit = time.monotonic()

    async def _token(self) -> str:
        return await self._provider.get_access_token()

    # ------------------------------------------------------------- native stream

    async def _register_stream(self, token: str, event_client: str) -> tuple[int, str]:
        url = f"{self._config.host.rstrip('/')}/core/query/v1/eql"
        params = {"eventclient": event_client, "stream": self._stream_name, "query": self._eql}
        async with httpx.AsyncClient(verify=self._config.verify_ssl, timeout=20.0) as client:
            resp = await client.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            body = ""
            with contextlib.suppress(Exception):
                body = resp.text[:400]
            return resp.status_code, body

    async def _run_stream(self) -> None:
        self._transport = "stream"
        attempt = 0
        while not self._stop.is_set():
            attempt += 1
            try:
                await self._status("connecting", f"attempt {attempt}")
                fell_back = await self._stream_once()
                if fell_back:
                    return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                detail = str(exc)[:300]
                # Only conclude "this path can't stream" if we never reached a live
                # sync. Once synced, a drop is just a disconnect (commonly the access
                # token expiring mid-stream) and must reconnect, not degrade to polling.
                if not self._ever_synced and attempt == 1 and self._mode == "auto":
                    await self._run_poll(f"native streaming unavailable: {detail}")
                    return
                await self._status("reconnecting", detail)
            if self._stop.is_set():
                return
            await self._sleep(RECONNECT_DELAY_MS / 1000.0)
            # Reconnect always re-authenticates and re-registers: the eventclient id
            # changes, and a token that expired mid-stream is renewed here.
            self._synced = False
            self._cache.reset()

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)

    async def _stream_once(self) -> bool:
        """Run one upstream connection. Returns True if it fell back to polling."""
        token = await self._token()
        token_exp = _jwt_expires_at(token)
        url = _ws_url(self._config.host)

        async with websockets.connect(
            url,
            additional_headers={"Authorization": f"Bearer {token}"},
            ssl=_ssl_context(bool(self._config.verify_ssl)),
            open_timeout=20,
            ping_interval=20,
            ping_timeout=20,
            max_size=None,
        ) as ws:
            self._last_activity = time.monotonic()
            await self._status("connected", "waiting for eventclient")
            pending_next = False

            async def send_next() -> None:
                with contextlib.suppress(Exception):
                    await ws.send(json.dumps({"type": "next", "stream": self._stream_name}))

            while not self._stop.is_set():
                # Renew the bearer proactively so the *next* reconnect is authenticated.
                if token_exp and time.time() >= token_exp - self._config.refresh_buffer_seconds:
                    with contextlib.suppress(Exception):
                        token = await self._token()
                        token_exp = _jwt_expires_at(token)

                timeout = max(KEEPALIVE_SEC, 1.0) if KEEPALIVE_SEC > 0 else 30.0
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                except asyncio.TimeoutError:
                    if STALE_SEC > 0 and time.monotonic() - self._last_activity > STALE_SEC:
                        raise RuntimeError("stream stale — no activity")
                    await send_next()
                    if self._cache.has_marks():
                        await self._emit_snapshot()
                    continue

                self._last_activity = time.monotonic()
                try:
                    envelope = json.loads(raw)
                except (TypeError, ValueError):
                    continue

                if envelope.get("type") == "register":
                    event_client = (envelope.get("msg") or {}).get("client")
                    if not event_client:
                        continue
                    status, body = await self._register_stream(token, str(event_client))
                    if status >= 400 and status != 409:
                        if self._mode == "auto":
                            await self._run_poll(
                                f"stream registration rejected (HTTP {status}) {body}".strip()
                            )
                            return True
                        raise RuntimeError(f"stream registration failed: HTTP {status} {body}")
                    await self._status("connected", "stream registered")
                    await send_next()
                    continue

                if envelope.get("stream") != self._stream_name:
                    continue

                msg = envelope.get("msg")
                if not isinstance(msg, dict):
                    await send_next()
                    continue

                for op in _iter_ops(msg):
                    if not isinstance(op, dict):
                        continue
                    for row_id in _delete_ids(op):
                        self._cache.delete(row_id)
                    iom = _insert_or_modify(op)
                    if not iom:
                        continue
                    for row in _op_rows(iom):
                        if not isinstance(row, dict):
                            continue
                        data = row.get("data")
                        if not isinstance(data, dict):
                            data = row
                        rid = row.get("id")
                        key = str(rid) if rid is not None else _row_signature(data)
                        self._cache.upsert(key, data)

                progress = msg.get("progress") if isinstance(msg.get("progress"), dict) else {}
                just_synced = bool(progress.get("sync_complete")) and not self._synced
                first_sync_ever = just_synced and not self._ever_synced
                if just_synced:
                    self._synced = True
                    self._ever_synced = True

                # Flow control first so the server keeps producing while we render.
                if NEXT_INTERVAL_MS > 0:
                    if not pending_next:
                        pending_next = True
                        await asyncio.sleep(NEXT_INTERVAL_MS / 1000.0)
                        pending_next = False
                await send_next()

                if just_synced:
                    if first_sync_ever and self._mode == "auto" and not self._cache.rows and self._baseline_rows:
                        # Registered fine but produced nothing while a plain query does
                        # return rows -> this path is not really streamable.
                        await self._run_poll(
                            "native stream returned no rows for a path that has data"
                        )
                        return True
                    await self._status("live", "synced")
                    await self._emit_snapshot(reason="synced", mark=False)
                    continue

                if not self._synced:
                    continue

                due = (time.monotonic() - self._last_emit) * 1000.0 >= EMIT_INTERVAL_MS
                if due and self._cache.has_marks():
                    await self._emit_snapshot()

        return False

    # ---------------------------------------------------------- polling fallback

    def set_baseline(self, rows: int | None) -> None:
        """Row count from the pre-flight single-shot query (streamability evidence)."""
        self._baseline_rows = rows

    async def _run_poll(self, reason: str) -> None:
        if self._single_shot is None:
            await self._status("stopped", f"{reason} (no polling fallback available)")
            return
        self._transport = "poll"
        self._synced = True
        await self._status("polling", reason)
        first_poll = True
        while not self._stop.is_set():
            try:
                result = await self._single_shot(self._eql)
                rows = (result.get("structuredContent") or {}).get("data") or []
                seen: set[str] = set()
                for idx, row in enumerate(rows):
                    if not isinstance(row, dict):
                        continue
                    key = _poll_row_key(row, idx)
                    seen.add(key)
                    self._cache.upsert(key, row)
                for stale in [k for k in self._cache.rows if k not in seen]:
                    self._cache.delete(stale)
                await self._emit_snapshot(reason="poll", mark=not first_poll)
                first_poll = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                await self._status("polling", f"poll failed: {str(exc)[:200]}")
            await self._sleep(self._poll_interval_ms / 1000.0)


_POLL_KEY_FIELDS = (
    "name",
    "ipv4-prefix",
    "ip-prefix",
    "ipv6-prefix",
    "mac-address",
    "ip-address",
    "neighbor",
    "key",
    "id",
)


def _poll_row_key(row: dict[str, Any], idx: int) -> str:
    """Stable identity for polled rows so change highlighting still works.

    Every dotted `*.name` scope key must contribute: EQL node-state rows are only
    unique across the whole scope chain (namespace + node + interface/network-instance),
    so keying on a subset silently collapses many rows into one.
    """
    parts: list[str] = []
    for key in sorted(row.keys()):
        if key.startswith(".") and (key == ".namespace.name" or key.endswith(".name")):
            val = row.get(key)
            if val is not None:
                parts.append(f"{key}={val}")
    for fld in _POLL_KEY_FIELDS:
        val = row.get(fld)
        if val is not None:
            parts.append(f"{fld}={val}")
            break
    if not parts:
        # No identity fields at all — fall back to full-row identity. Any change then
        # reads as remove+add rather than "changed", but rows are never merged.
        return f"sig:{_row_signature(row)}"
    return "|".join(parts)
