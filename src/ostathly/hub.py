"""Connections to universities: session loading, silent refresh, keep-alive."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, TypeVar

import httpx

from .blackboard.api import BlackboardAPI
from .blackboard.http import GuardedClient
from .config import Settings
from .errors import InvalidInput, SessionExpired, SessionMissing
from .session.store import SessionRecord, SessionStore
from .universities import University, resolve

T = TypeVar("T")

Refresher = Callable[[University, Settings, SessionStore], Awaitable[SessionRecord | None]]


@dataclass
class Connection:
    university: University
    record: SessionRecord
    client: GuardedClient
    api: BlackboardAPI


class Hub:
    def __init__(
        self,
        settings: Settings,
        store: SessionStore | None = None,
        *,
        refresher: Refresher | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.store = store or SessionStore(settings)
        self._refresher = refresher
        self._transport = transport
        self._conns: dict[str, Connection] = {}
        self._conn_mtime: dict[str, int | None] = {}
        self._lock = asyncio.Lock()

    def _session_mtime(self, university_id: str) -> int | None:
        try:
            return self.store._path(university_id).stat().st_mtime_ns
        except (OSError, AttributeError):
            return None

    # ------------------------------------------------------------------ resolution
    def pick_university(self, ref: str | None) -> University:
        if ref:
            return resolve(ref)
        connected = self.store.connected()
        if len(connected) == 1:
            return resolve(connected[0])
        if not connected:
            raise SessionMissing(
                "No university is connected yet.",
                action="Call connect_university with your university (e.g. 'uoh').",
            )
        raise InvalidInput("More than one university is connected; pass `university`.", connected=connected)

    def _build(self, university: University, record: SessionRecord) -> Connection:
        client = GuardedClient(
            record,
            rate=self.settings.rate_per_second,
            burst=self.settings.burst,
            max_in_flight=self.settings.max_in_flight,
            on_cookies_changed=self.store.save,
            transport=self._transport,
        )
        return Connection(university, record, client, BlackboardAPI(client, record.bb_user_id))

    async def connection(self, ref: str | None = None) -> Connection:
        university = self.pick_university(ref)
        async with self._lock:
            conn = self._conns.get(university.id)
            disk_mtime = self._session_mtime(university.id)
            if conn is not None and disk_mtime is not None and disk_mtime != self._conn_mtime.get(university.id):
                # Session file was refreshed on disk (e.g., via `ostathly login`); hot-reload cleanly.
                self._conns.pop(university.id, None)
                await conn.client.aclose()
                conn = None
            if conn is None:
                record = self.store.load(university.id)
                conn = self._build(university, record)
                self._conns[university.id] = conn
                self._conn_mtime[university.id] = self._session_mtime(university.id)
            return conn

    async def drop(self, university_id: str) -> None:
        conn = self._conns.pop(university_id, None)
        self._conn_mtime.pop(university_id, None)
        if conn:
            await conn.client.aclose()

    # ------------------------------------------------------------------ calls with refresh
    async def run(self, ref: str | None, fn: Callable[[Connection], Awaitable[T]]) -> T:
        conn = await self.connection(ref)
        try:
            return await fn(conn)
        except SessionExpired:
            self.store.log_event(conn.university.id, "expired")
            refreshed = await self._try_refresh(conn.university)
            if refreshed is None:
                raise SessionExpired(
                    f"Your {conn.university.short} Blackboard session has expired.",
                    university=conn.university.id,
                    action="Call connect_university to log in again (a browser window opens on this computer).",
                )
            return await fn(refreshed)

    async def _try_refresh(self, university: University) -> Connection | None:
        await self.drop(university.id)
        if self._refresher is None:
            return None
        record = await self._refresher(university, self.settings, self.store)
        if record is None:
            return None
        conn = self._build(university, record)
        self._conns[university.id] = conn
        self._conn_mtime[university.id] = self._session_mtime(university.id)
        return conn

    async def verify(self, ref: str | None = None) -> dict[str, Any]:
        async def go(conn: Connection) -> dict[str, Any]:
            me = await conn.api._get("/learn/api/public/v1/users/me", cache=False)
            if str(me.get("id")) != conn.record.bb_user_id:
                raise SessionExpired("Session now belongs to a different user.")
            self.store.touch_verified(conn.record)
            return conn.record.public_view()

        return await self.run(ref, go)

    async def keepalive_loop(self) -> None:
        minutes = self.settings.keepalive_minutes
        if minutes <= 0:
            return
        while True:
            await asyncio.sleep(minutes * 60)
            for uid in self.store.connected():
                try:
                    await self.verify(uid)
                    self.store.log_event(uid, "keepalive_ok", **(self._conns[uid].record.bbrouter_info() if uid in self._conns else {}))
                except Exception as exc:  # keep looping; never crash the server
                    self.store.log_event(uid, "keepalive_failed", error=getattr(exc, "code", type(exc).__name__))

    async def aclose(self) -> None:
        for uid in list(self._conns):
            await self.drop(uid)
