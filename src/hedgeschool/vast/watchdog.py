"""Keeps every rented GPU accountable.

Each tick it asks Vast for the state of every instance this run rented, charges
the ledger for GPU time actually held, and destroys anything that is stuck,
idle, or would push the run past its cap. An evicted (outbid) interruptible
instance is reported so the school can move the lesson elsewhere.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..ledger import Ledger
from ..log import RunLog

RUNNING = {"running"}
STARTING = {"loading", "created", "scheduling"}
DEAD = {"exited", "offline", "unknown", "stopped"}


@dataclass
class Tracked:
    id: int
    dph: float
    interruptible: bool
    role: str
    first_seen: float
    last_charge: float
    last_activity: float
    status: str = "created"
    not_running_since: float | None = None
    evicted: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


class Watchdog:
    def __init__(self, client: Any, ledger: Ledger, log: RunLog, *, idle_s: float = 600, stuck_s: float = 360,
                 clock: Callable[[], float] = time.monotonic):
        self.client, self.ledger, self.log = client, ledger, log
        self.idle_s, self.stuck_s, self.clock = idle_s, stuck_s, clock
        self.tracked: dict[int, Tracked] = {}
        self.on_evicted: Callable[[Tracked], Any] | None = None

    def track(self, instance_id: int, dph: float, interruptible: bool, role: str, **meta: Any) -> None:
        now = self.clock()
        self.tracked[instance_id] = Tracked(instance_id, dph, interruptible, role, now, now, now, meta=meta)

    def note_activity(self, instance_id: int) -> None:
        if t := self.tracked.get(instance_id):
            t.last_activity = self.clock()

    async def _destroy(self, t: Tracked, reason: str) -> None:
        try:
            await self.client.destroy(t.id)
        except Exception as exc:
            if "no_such_instance" not in str(exc) and "404" not in str(exc):
                raise  # anything but "already gone" is a real problem
        finally:
            self.tracked.pop(t.id, None)
            self.log.append("watchdog", "instance.destroyed", {"id": t.id, "reason": reason, "role": t.role})

    async def destroy_all(self, reason: str) -> None:
        for t in list(self.tracked.values()):
            await self._destroy(t, reason)

    async def tick(self) -> None:
        now = self.clock()
        for t in list(self.tracked.values()):
            info = await self.client.show(t.id)
            status = str(info.get("actual_status") or info.get("cur_state") or "unknown")
            dph = float(info.get("dph_total") or t.dph)
            if t.status in RUNNING or t.status in STARTING:
                self.ledger.charge("vast.gpu", dph * (now - t.last_charge) / 3600, {"instance": t.id, "role": t.role})
            t.last_charge = now
            if status != t.status:
                self.log.append("watchdog", "instance.status", {"id": t.id, "from": t.status, "to": status,
                                                                "msg": str(info.get("status_msg") or "")[:200]})
                if status in RUNNING:
                    t.last_activity = now
            t.status = status
            if status in RUNNING:
                t.not_running_since = None
                if now - t.last_activity > self.idle_s:
                    await self._destroy(t, f"idle for {int(now - t.last_activity)}s")
                continue
            t.not_running_since = t.not_running_since or now
            if status in DEAD and t.interruptible and t.meta.get("was_running") and not t.evicted:
                t.evicted = True
                self.log.append("watchdog", "instance.evicted", {"id": t.id, "role": t.role})
                if self.on_evicted:
                    res = self.on_evicted(t)
                    if asyncio.iscoroutine(res):
                        await res
                await self._destroy(t, "evicted; checkpoint lives off-box")
                continue
            if now - t.not_running_since > self.stuck_s:
                await self._destroy(t, f"stuck in '{status}' for {int(now - t.not_running_since)}s")
        for t in self.tracked.values():
            if t.status in RUNNING:
                t.meta["was_running"] = True
        if self.ledger.spent() >= self.ledger.cap_usd and self.tracked:
            await self.destroy_all(f"budget cap ${self.ledger.cap_usd:.2f} reached")

    async def run(self, interval: float = 20.0) -> None:
        while True:
            try:
                await self.tick()
            except Exception as exc:  # keep guarding even if one poll fails
                self.log.append("watchdog", "watchdog.error", {"error": repr(exc)[:300]})
            await asyncio.sleep(interval)
