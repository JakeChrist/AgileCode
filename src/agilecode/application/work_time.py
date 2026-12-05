"""Measured ticket work time, persisted as one aggregate per ticket."""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from agilecode.adapters.store import decode, encode
from agilecode.core.types import now
from .coordination import settle


@dataclass
class _Live:
    record: dict
    sources: dict = field(default_factory=dict)
    waits: dict = field(default_factory=dict)
    anchor: float | None = None
    session_start: str | None = None
    heartbeat: asyncio.Task | None = None


class TicketWorkTime:
    """Count the union of active execution intervals, not calendar age.

    Only measured time is persisted. An unclean shutdown loses at most the
    unflushed interval in normal operation, never charges the offline interval.
    """

    KINDS = frozenset({'execution', 'integration', 'background_jobs', 'cleanup'})
    CHECKPOINT_SECONDS = 30

    def __init__(self, store, *, monotonic=time.monotonic, timestamp=now):
        self.store = store
        self.monotonic = monotonic
        self.timestamp = timestamp
        self._lock = asyncio.Lock()
        self._live: dict[str, _Live] = {}

    async def _rows(self, ticket_id=None):
        sql = ("SELECT t.id AS ticket_id,r.first_run,a.data FROM tickets t "
               "LEFT JOIN (SELECT ticket_id,MIN(created) AS first_run FROM runs GROUP BY ticket_id) r "
               "ON r.ticket_id=t.id LEFT JOIN activity a ON a.ticket_id=t.id AND a.kind='TicketWorkTime'")
        return await self.store.query(sql + (" WHERE t.id=?" if ticket_id is not None else ""),
                                      (ticket_id,) if ticket_id is not None else ())

    async def _save(self, ticket_id, record):
        def write(c):
            updated = c.execute("UPDATE activity SET data=? WHERE ticket_id=? AND kind='TicketWorkTime'",
                                (encode(record), ticket_id))
            if not updated.rowcount:
                c.execute("INSERT INTO activity(ticket_id,kind,data,created) VALUES(?,?,?,?)",
                          (ticket_id, 'TicketWorkTime', encode(record), record['recorded_since']))
        await self.store.transaction(write)

    async def _checkpoint(self, ticket_id, live):
        mark = self.monotonic()
        live.record['active_work_seconds'] += max(0.0, mark - live.anchor)
        live.record['last_worked_on'] = self.timestamp()
        live.anchor = mark
        await self._save(ticket_id, live.record)

    async def _heartbeat(self, ticket_id, live):
        while True:
            await asyncio.sleep(self.CHECKPOINT_SECONDS)
            async with self._lock:
                if self._live.get(ticket_id) is not live or live.anchor is None:
                    return
                await self._checkpoint(ticket_id, live)

    async def _reconcile(self, ticket_id, live):
        active = any(not live.waits.get(kind) for kind in live.sources.values())
        if active and live.anchor is None:
            live.anchor = self.monotonic()
            live.session_start = live.record['last_worked_on'] = self.timestamp()
            await self._save(ticket_id, live.record)
            live.heartbeat = asyncio.create_task(self._heartbeat(ticket_id, live))
        elif not active and live.anchor is not None:
            await self._checkpoint(ticket_id, live)
            live.anchor = live.session_start = None
            if live.heartbeat:
                live.heartbeat.cancel()
                live.heartbeat = None

    async def _begin(self, ticket_id, token, kind):
        async with self._lock:
            live = self._live.get(ticket_id)
            if live is None:
                rows = await self._rows(ticket_id)
                if not rows:
                    return
                row = rows[0]
                stamp = self.timestamp()
                live = self._live[ticket_id] = _Live(decode(row['data']) or {
                    'first_started': row['first_run'] or stamp,
                    'recorded_since': stamp,
                    'last_worked_on': stamp,
                    'active_work_seconds': 0.0,
                })
            live.sources[token] = kind
            await self._reconcile(ticket_id, live)

    async def _end(self, ticket_id, token):
        async with self._lock:
            live = self._live.get(ticket_id)
            if live is None or token not in live.sources:
                return
            kind = live.sources.pop(token)
            if kind not in live.sources.values():
                live.waits.pop(kind, None)
            await self._reconcile(ticket_id, live)
            if not live.sources:
                self._live.pop(ticket_id)

    @asynccontextmanager
    async def track(self, ticket_id, kind):
        if kind not in self.KINDS:
            yield
            return
        token = object()
        try:
            await settle(self._begin(ticket_id, token, kind))
            yield
        finally:
            await settle(self._end(ticket_id, token))

    async def suspend(self, ticket_id, kind, wait_id):
        async with self._lock:
            live = self._live.get(ticket_id)
            if live and kind in live.sources.values():
                live.waits.setdefault(kind, set()).add(wait_id)
                await self._reconcile(ticket_id, live)

    async def resume(self, ticket_id, kind, wait_id):
        async with self._lock:
            live = self._live.get(ticket_id)
            if live and kind in live.sources.values():
                live.waits.get(kind, set()).discard(wait_id)
                await self._reconcile(ticket_id, live)

    async def summaries(self, ticket_id=None):
        async with self._lock:
            rows = await self._rows(ticket_id)
            result = {}
            for row in rows:
                live = self._live.get(row['ticket_id'])
                data = dict(live.record) if live else decode(row['data'])
                if data is None:
                    data = {'first_started': row['first_run'], 'recorded_since': None,
                            'last_worked_on': None,
                            'active_work_seconds': None if row['first_run'] else 0.0}
                data['current_session_start'] = live.session_start if live else None
                if live and live.anchor is not None:
                    data['active_work_seconds'] += max(0.0, self.monotonic() - live.anchor)
                    data['last_worked_on'] = self.timestamp()
                if data['active_work_seconds'] is not None:
                    data['active_work_seconds'] = round(data['active_work_seconds'], 3)
                result[row['ticket_id']] = data
            return result

    async def summary(self, ticket_id):
        return (await self.summaries(ticket_id)).get(ticket_id)
