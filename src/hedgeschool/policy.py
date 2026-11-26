"""Which actions a person must sign off on, and the queue where they do it.

The rules live in code, not in any prompt: an agent cannot talk its way past them.
A request that nobody answers in time is a refusal.
"""

from __future__ import annotations

import asyncio
import itertools
from typing import Any

from pydantic import BaseModel, Field

from .ledger import Ledger
from .log import RunLog


class Action(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    actor: str
    est_usd: float = 0.0


class PolicyConfig(BaseModel):
    bid_threshold: float = 0.60
    approval_timeout_s: float = 900.0


RENT_TOOLS = {"propose_rent", "relocate", "bench_offers"}


class Policy:
    def __init__(self, cfg: PolicyConfig):
        self.cfg = cfg

    def needs_approval(self, action: Action, ledger: Ledger) -> str | None:
        a = action.args
        if action.tool in RENT_TOOLS:
            what = f"{len(a['offer_ids'])} machines for a benchmark" if "offer_ids" in a else a.get("gpu_name", "a GPU")
            parts = [f"rent {what} (est ${action.est_usd:.2f})"]
            if not a.get("interruptible", True):
                parts.append("on-demand instance")
            bid = a.get("bid")
            if bid is not None and float(bid) > self.cfg.bid_threshold:
                parts.append(f"bid ${float(bid):.2f}/h above ${self.cfg.bid_threshold:.2f}/h")
            return "; ".join(parts)
        if action.tool == "publish":
            return "publish the graduate"
        if action.tool == "raise_budget":
            return f"raise the budget cap to ${float(a.get('cap_usd', 0)):.2f}"
        if action.tool == "destroy" and a.get("unsynced_ckpt"):
            return "destroy an instance holding an unsynced checkpoint"
        return None

    def hard_block(self, action: Action, ledger: Ledger) -> str | None:
        if action.est_usd > 0 and ledger.would_exceed(action.est_usd):
            return f"would exceed the ${ledger.cap_usd:.2f} cap (spent ${ledger.spent():.2f}, needs ${action.est_usd:.2f})"
        return None


class ApprovalQueue:
    def __init__(self, log: RunLog, timeout_s: float = 900.0):
        self.log = log
        self.timeout_s = timeout_s
        self._ids = itertools.count(1)
        self._waiting: dict[str, tuple[dict[str, Any], asyncio.Future[bool]]] = {}

    def pending(self) -> list[dict[str, Any]]:
        return [info for info, _ in self._waiting.values()]

    async def request(self, action: Action, reason: str) -> bool:
        aid = f"a{next(self._ids)}"
        info = {"id": aid, "tool": action.tool, "actor": action.actor, "args": action.args,
                "est_usd": round(action.est_usd, 4), "reason": reason}
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._waiting[aid] = (info, fut)
        self.log.append("policy", "approval.request", info)
        try:
            return await asyncio.wait_for(fut, timeout=self.timeout_s)
        except asyncio.TimeoutError:
            self.log.append("policy", "approval.timeout", {"id": aid})
            return False
        finally:
            self._waiting.pop(aid, None)

    def resolve(self, approval_id: str, approved: bool, by: str) -> bool:
        item = self._waiting.get(approval_id)
        if not item or item[1].done():
            return False
        self.log.append("policy", "approval.resolved", {"id": approval_id, "approved": approved, "by": by})
        item[1].get_loop().call_soon_threadsafe(item[1].set_result, approved)
        return True
