"""Builds a real School from the environment."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from .campus_backend import LocalCampus, LocalEvaluator, VastCampus
from .llm import LLM
from .school import School, SchoolConfig
from .server import RUNS
from .vast import VastClient
from .vast.watchdog import Watchdog


class ReferenceModel:
    """A much larger open model sitting the same exam, as the bar to beat."""

    def __init__(self, llm: LLM, concurrency: int = 8):
        self.llm, self.sem = llm, asyncio.Semaphore(concurrency)
        self._billed = 0.0

    async def complete(self, prompts: list[str]) -> list[str]:
        async def one(p: str) -> str:
            async with self.sem:
                try:
                    return await self.llm.chat([{"role": "user", "content": p}], temperature=0.0, max_tokens=1024)
                except Exception:
                    return ""

        return list(await asyncio.gather(*(one(p) for p in prompts)))

    def take_cost(self) -> float:
        cost = self.llm.usage.usd - self._billed
        self._billed = self.llm.usage.usd
        return cost


def make_school(run_id: str, cap_usd: float = 3.0) -> School:
    cfg = SchoolConfig(cap_usd=cap_usd, student=os.environ.get("HS_STUDENT", "Qwen/Qwen3.5-0.8B"))
    brain = os.environ.get("HS_LLM_MODEL", "inkling-2-mini")
    reference = ReferenceModel(LLM("https://api.venice.ai/api/v1", os.environ["VENICE_API_KEY"],
                                   os.environ.get("HS_REFERENCE_MODEL", "qwen-3-8-27b")))
    evaluator = LocalEvaluator(cfg.student, RUNS / run_id / "exam" / "hall")
    vast: Any = None
    if os.environ.get("HS_CAMPUS", "local") == "vast":
        vast = VastClient(os.environ["VAST_API_KEY"])
        campus: Any = VastCampus(vast, os.environ["HF_TOKEN"], os.environ["HS_HF_NAMESPACE"])
    else:
        campus = LocalCampus()
    school = School(run_id, RUNS, cfg, llm_for=lambda role: LLM.from_env(brain), campus=campus,
                    evaluator=evaluator, reference=reference, vast=vast)
    if vast is not None:
        school.watchdog = Watchdog(vast, school.ledger, school.log)
        school.watchdog.on_evicted = school._on_evicted
    return school
