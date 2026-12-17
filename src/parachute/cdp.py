"""A small asyncio Chrome DevTools Protocol client: one websocket to the browser, flat sessions per tab."""

from __future__ import annotations

import asyncio
import itertools
import json
import urllib.request
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import websockets


class CDPError(RuntimeError):
    pass


class SetupError(RuntimeError):
    """Something to fix before any run can work, such as Chrome or the model sign-in; the message says what to do."""


def _version(endpoint: str) -> dict:
    with urllib.request.urlopen(endpoint.rstrip("/") + "/json/version", timeout=5) as r:
        return json.load(r)


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._handlers: dict[str, list[Callable[[dict, str | None], Any]]] = defaultdict(list)
        self._tasks: set[asyncio.Task] = set()
        self._reader = asyncio.create_task(self._read())

    @classmethod
    async def connect(cls, endpoint: str = "http://127.0.0.1:9222") -> CDP:
        """Connect to a browser by its DevTools HTTP endpoint or a ws:// URL."""
        url = endpoint
        try:
            if endpoint.startswith("http"):
                url = (await asyncio.to_thread(_version, endpoint))["webSocketDebuggerUrl"]
            ws = await websockets.connect(url, max_size=None, ping_interval=None)
        except (OSError, ValueError, KeyError, websockets.WebSocketException) as e:
            raise SetupError(f"can't reach Chrome at {endpoint}: start Chrome with --remote-debugging-port=9222 "
                             "(see the README), or point --cdp at one that is running") from e
        return cls(ws)

    async def send(self, method: str, params: dict | None = None, session: str | None = None,
                   timeout: float = 30) -> dict:
        msg_id = next(self._ids)
        msg: dict[str, Any] = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        fut = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        await self.ws.send(json.dumps(msg))
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(msg_id, None)

    def on(self, method: str, handler: Callable[[dict, str | None], Any]) -> Callable[[], None]:
        """Call handler(params, session_id) for every event named method; returns an unsubscribe function."""
        self._handlers[method].append(handler)
        return lambda: self._handlers[method].remove(handler)

    async def wait_for(self, method: str, session: str | None = None, timeout: float = 10,
                       predicate: Callable[[dict], bool] | None = None) -> dict:
        fut = asyncio.get_running_loop().create_future()

        def handler(params, sid):
            if (session is None or sid == session) and (predicate is None or predicate(params)) and not fut.done():
                fut.set_result(params)

        off = self.on(method, handler)
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            off()

    async def _read(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.get(msg["id"])
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(CDPError(f"{msg['error'].get('message')} ({msg['error'].get('code')})"))
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    for handler in list(self._handlers.get(msg.get("method"), ())):
                        result = handler(msg.get("params", {}), msg.get("sessionId"))
                        if asyncio.iscoroutine(result):
                            task = asyncio.ensure_future(result)
                            self._tasks.add(task)
                            task.add_done_callback(self._tasks.discard)
        except websockets.ConnectionClosed:
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(CDPError("browser connection closed"))

    async def close(self):
        self._reader.cancel()
        await self.ws.close()
