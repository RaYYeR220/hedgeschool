"""Spend accounting for one run. Every charge is a log event, so the receipt is replayable."""

from __future__ import annotations

from typing import Any

from .log import RunLog


class Ledger:
    def __init__(self, log: RunLog, cap_usd: float):
        self.log = log
        self.cap_usd = cap_usd
        self._spent = sum(
            float(e.payload.get("usd", 0.0)) for e in log.events() if e.kind == "ledger.charge"
        )

    def spent(self) -> float:
        return self._spent

    def remaining(self) -> float:
        return max(0.0, self.cap_usd - self._spent)

    def charge(self, source: str, usd: float, detail: dict[str, Any] | None = None) -> None:
        if usd <= 0:
            return
        self._spent += usd
        self.log.append(
            "ledger",
            "ledger.charge",
            {"source": source, "usd": round(usd, 6), "total": round(self._spent, 6), "cap": self.cap_usd, **(detail or {})},
        )

    def would_exceed(self, usd: float) -> bool:
        return self._spent + usd > self.cap_usd + 1e-9

    @staticmethod
    def projected(dph: float, hours: float) -> float:
        return dph * hours
