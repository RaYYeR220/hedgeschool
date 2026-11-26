"""Append-only, hash-chained run log.

Every event carries the hash of the previous one, so a replay can be checked
for edits, drops and reordering after the fact (`verify_chain`).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator

from pydantic import BaseModel

GENESIS = "0" * 64


class Event(BaseModel):
    seq: int
    ts: float
    run_id: str
    actor: str
    kind: str
    payload: dict[str, Any]
    prev: str
    hash: str = ""

    def body(self) -> dict[str, Any]:
        return self.model_dump(exclude={"hash"})


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


def event_hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(body)).hexdigest()


def load_events(path: Path) -> list[Event]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(Event.model_validate_json(line))
    return out


def verify_chain(events: list[Event]) -> tuple[bool, int | None]:
    """Return (True, None) for an intact chain, else (False, index of the first bad event)."""
    prev = GENESIS
    for i, e in enumerate(events):
        if e.seq != i or e.prev != prev or event_hash(e.body()) != e.hash:
            return False, i
        prev = e.hash
    return True, None


class RunLog:
    def __init__(self, path: Path, run_id: str):
        self.path = Path(path)
        self.run_id = run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._events: list[Event] = load_events(self.path)
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Event]]] = []

    def head(self) -> str:
        return self._events[-1].hash if self._events else GENESIS

    def events(self) -> list[Event]:
        return list(self._events)

    def append(self, actor: str, kind: str, payload: dict[str, Any] | None = None) -> Event:
        with self._lock:
            e = Event(
                seq=len(self._events),
                ts=round(time.time(), 3),
                run_id=self.run_id,
                actor=actor,
                kind=kind,
                payload=payload or {},
                prev=self.head(),
            )
            e.hash = event_hash(e.body())
            with self.path.open("a", encoding="utf-8") as f:
                f.write(e.model_dump_json() + "\n")
            self._events.append(e)
            subs = list(self._subs)
        for loop, q in subs:
            loop.call_soon_threadsafe(q.put_nowait, e)
        return e

    async def subscribe(self, from_seq: int = 0) -> AsyncIterator[Event]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Event] = asyncio.Queue()
        with self._lock:
            backlog = self._events[from_seq:]
            self._subs.append((loop, q))
        try:
            last = from_seq - 1
            for e in backlog:
                last = e.seq
                yield e
            while True:
                e = await q.get()
                if e.seq > last:
                    last = e.seq
                    yield e
        finally:
            with self._lock:
                self._subs = [s for s in self._subs if s[1] is not q]
