"""MCP server: lets any coding agent enrol a skill, watch a run and pass sign-off requests to its human.

Run with `hedgeschool-mcp` (stdio). It talks to a running `hedgeschool serve`.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

SERVER = os.environ.get("HEDGESCHOOL_SERVER", "http://127.0.0.1:8765")
mcp = MCPServer("hedgeschool", instructions="Teach a small open model a new skill on rented Vast.ai GPUs. Rentals and publishing wait for the human owner; never decide a sign-off without them.")


def _owner() -> dict[str, str]:
    tok = os.environ.get("HEDGESCHOOL_OWNER_TOKEN", "")
    return {"X-Owner-Token": tok} if tok else {}


@mcp.tool()
def enroll(request: str, cap_usd: float = 3.0) -> dict[str, Any]:
    """Start a run that teaches the student a new skill. `request` is one line, e.g.
    'teach a model to resolve casual date phrases to YYYY-MM-DD'. Spends real money up to `cap_usd`;
    every rental still waits for the owner's sign-off."""
    r = httpx.post(f"{SERVER}/api/enroll", json={"request": request, "cap_usd": cap_usd}, headers=_owner(), timeout=30)
    r.raise_for_status()
    return r.json()


@mcp.tool()
def runs() -> list[dict[str, Any]]:
    """List runs, newest first, with spend so far."""
    return httpx.get(f"{SERVER}/api/runs", timeout=30).json()


@mcp.tool()
def pending_signoffs(run_id: str) -> list[dict[str, Any]]:
    """Sign-off requests waiting on the owner for this run (rentals, high bids, publishing)."""
    return httpx.get(f"{SERVER}/api/runs/{run_id}/approvals", timeout=30).json()


@mcp.tool()
def decide(run_id: str, approval_id: str, approved: bool) -> dict[str, Any]:
    """Answer a sign-off request. Only do this when the human explicitly told you their decision."""
    r = httpx.post(f"{SERVER}/api/runs/{run_id}/approvals/{approval_id}", json={"approved": approved},
                   headers=_owner(), timeout=30)
    return {"status": r.status_code, "body": r.json() if r.content else None}


@mcp.tool()
def verify(run_id: str) -> dict[str, Any]:
    """Check the run log's hash chain: returns ok, the first broken event if any, and the head hash."""
    return httpx.get(f"{SERVER}/api/runs/{run_id}/verify", timeout=30).json()


@mcp.tool()
def market(interruptible: bool = True) -> dict[str, Any]:
    """Cheapest live single-GPU offers on Vast.ai right now."""
    data = httpx.get(f"{SERVER}/api/market", params={"interruptible": interruptible}, timeout=60).json()
    return {"offers": data["offers"][:20]}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
