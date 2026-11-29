"""HTTP surface: live event streams, the sign-off queue, enrolment and the market.

Anyone can watch. Only the owner (HEDGESCHOOL_OWNER_TOKEN) can enrol a skill or
answer a sign-off request, because those spend real money.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .log import RunLog, load_events, verify_chain
from .vast import default_query, search_offers

RUNS = Path(os.environ.get("HEDGESCHOOL_RUNS", "runs")).resolve()


class EnrollBody(BaseModel):
    request: str
    cap_usd: float = 3.0
    resources: list[str] = []


class Decision(BaseModel):
    approved: bool


def create_app(make_school: Any = None) -> FastAPI:
    app = FastAPI(title="Hedgeschool")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    active: dict[str, Any] = {}
    tasks: dict[str, asyncio.Task[Any]] = {}
    market_cache: dict[str, Any] = {"t": 0.0, "data": None}
    owner = os.environ.get("HEDGESCHOOL_OWNER_TOKEN", "")

    def require_owner(token: str | None) -> None:
        if not owner or not token or not secrets.compare_digest(token, owner):
            raise HTTPException(401, "owner token required")

    def public(payload: dict[str, Any], is_owner: bool, finished: bool) -> dict[str, Any]:
        if payload.get("private") and not (is_owner or finished):
            return {"sealed": True, "private": payload["private"]}
        return payload

    def finished(run_id: str) -> bool:
        evs = load_events(RUNS / run_id / "log.jsonl")
        return bool(evs) and evs[-1].kind in ("receipt", "run.failed")

    @app.get("/api/runs")
    def runs() -> list[dict[str, Any]]:
        out = []
        for d in sorted(RUNS.glob("*/log.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
            evs = load_events(d)
            if not evs:
                continue
            start = next((e for e in evs if e.kind == "run.start"), None)
            out.append({"run_id": d.parent.name, "request": start.payload.get("request") if start else None,
                        "events": len(evs), "last": evs[-1].kind, "active": d.parent.name in active,
                        "spent_usd": max([e.payload.get("total", 0) for e in evs if e.kind == "ledger.charge"] or [0])})
        return out

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request, since: int = 0,
                     x_owner_token: str | None = Header(default=None)) -> StreamingResponse:
        path = RUNS / run_id / "log.jsonl"
        if not path.exists():
            raise HTTPException(404, "no such run")
        is_owner = bool(owner and x_owner_token and secrets.compare_digest(x_owner_token, owner))
        log: RunLog = active[run_id].log if run_id in active else RunLog(path, run_id)
        done = finished(run_id)

        async def stream():
            async for e in log.subscribe(from_seq=since):
                if await request.is_disconnected():
                    break
                d = e.model_dump()
                d["payload"] = public(d["payload"], is_owner, done)
                yield f"id: {e.seq}\ndata: {json.dumps(d, ensure_ascii=False, default=str)}\n\n"
                if run_id not in active and e.seq == len(log.events()) - 1:
                    break

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/verify")
    def verify(run_id: str) -> dict[str, Any]:
        evs = load_events(RUNS / run_id / "log.jsonl")
        ok, bad = verify_chain(evs)
        return {"ok": ok, "first_bad": bad, "events": len(evs), "head": evs[-1].hash if evs else None}

    @app.get("/api/runs/{run_id}/approvals")
    def approvals(run_id: str) -> list[dict[str, Any]]:
        school = active.get(run_id)
        return school.queue.pending() if school else []

    @app.post("/api/runs/{run_id}/approvals/{approval_id}")
    def decide(run_id: str, approval_id: str, body: Decision,
               x_owner_token: str | None = Header(default=None)) -> dict[str, Any]:
        require_owner(x_owner_token)
        school = active.get(run_id)
        if not school or not school.queue.resolve(approval_id, body.approved, by="owner"):
            raise HTTPException(404, "no such pending request")
        return {"ok": True}

    @app.post("/api/runs/{run_id}/drill/evict")
    async def drill(run_id: str, x_owner_token: str | None = Header(default=None)) -> dict[str, Any]:
        require_owner(x_owner_token)
        school = active.get(run_id)
        if not school:
            raise HTTPException(404, "no such active run")
        return await school.drill_evict(by="owner")

    @app.post("/api/enroll")
    async def enroll(body: EnrollBody, x_owner_token: str | None = Header(default=None)) -> dict[str, Any]:
        require_owner(x_owner_token)
        if make_school is None:
            raise HTTPException(503, "this server only replays runs")
        run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        school = make_school(run_id, body.cap_usd)
        school.resources = list(body.resources)
        active[run_id] = school

        async def go() -> None:
            try:
                await school.run(body.request)
            except Exception:
                pass  # the failure is already in the run log
            finally:
                active.pop(run_id, None)

        tasks[run_id] = asyncio.create_task(go())
        return {"run_id": run_id}

    @app.get("/api/market")
    async def market(interruptible: bool = True) -> dict[str, Any]:
        if market_cache["data"] is not None and time.time() - market_cache["t"] < 30:
            return market_cache["data"]
        q = default_query(limit=64)
        if interruptible:
            q.update({"type": "bid", "order": [["min_bid", "asc"]]})
        offers = await search_offers(q)
        data = {"fetched_at": time.time(), "offers": [o.model_dump() for o in offers]}
        market_cache.update(t=time.time(), data=data)
        return data

    return app
