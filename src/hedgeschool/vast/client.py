"""Thin async client for the Vast.ai REST API (v0).

Market search works without an API key; everything that rents, inspects or
destroys instances uses the account key. Vast answers bursts with HTTP 429 and
no Retry-After header, so every call backs off on its own.
"""

from __future__ import annotations

import asyncio
import json
import random
from typing import Any

import httpx
from pydantic import BaseModel

API = "https://console.vast.ai/api/v0"
LABEL_PREFIX = "hedgeschool:"


class Offer(BaseModel):
    id: int
    gpu_name: str
    num_gpus: int = 1
    gpu_ram_gb: float
    dph: float
    min_bid: float | None = None
    reliability: float = 0.0
    cuda_max_good: float = 0.0
    inet_down: float = 0.0
    inet_up: float = 0.0
    disk_gb: float = 0.0
    cpu_arch: str = "amd64"
    verified: bool = False
    geolocation: str = ""
    dlperf: float = 0.0
    dlperf_per_dph: float = 0.0
    storage_cost: float = 0.0
    host_id: int | None = None
    machine_id: int | None = None
    transfer_usd_per_tb: float = 0.0  # what the host charges per TB moved (worst of up and down)

    @classmethod
    def from_api(cls, o: dict[str, Any]) -> "Offer":
        return cls(
            id=int(o["id"]),
            gpu_name=o.get("gpu_name", "?"),
            num_gpus=int(o.get("num_gpus") or 1),
            gpu_ram_gb=round(float(o.get("gpu_ram") or 0) / 1024, 1),
            dph=float(o.get("dph_total") or 0),
            min_bid=float(o["min_bid"]) if o.get("min_bid") is not None else None,
            reliability=float(o.get("reliability2") or o.get("reliability") or 0),
            cuda_max_good=float(o.get("cuda_max_good") or 0),
            inet_down=float(o.get("inet_down") or 0),
            inet_up=float(o.get("inet_up") or 0),
            disk_gb=float(o.get("disk_space") or 0),
            cpu_arch=o.get("cpu_arch") or "amd64",
            verified=o.get("verification") == "verified",
            geolocation=o.get("geolocation") or "",
            dlperf=float(o.get("dlperf") or 0),
            dlperf_per_dph=float(o.get("dlperf_per_dphtotal") or 0),
            storage_cost=float(o.get("storage_cost") or 0),
            host_id=o.get("host_id"),
            machine_id=o.get("machine_id"),
            transfer_usd_per_tb=round(max(float(o.get("internet_up_cost_per_tb") or 0),
                                          float(o.get("internet_down_cost_per_tb") or 0)), 2),
        )


class VastError(RuntimeError):
    pass


async def _request(
    client: httpx.AsyncClient, method: str, url: str, *, tries: int = 6, base_delay: float = 0.5, **kw: Any
) -> httpx.Response:
    for k in range(tries):
        r = await client.request(method, url, **kw)
        if r.status_code != 429:
            return r
        await asyncio.sleep(base_delay * (2**k) * (0.5 + random.random()))
    raise VastError(f"{method} {url}: still rate-limited after {tries} tries")


def default_query(**overrides: Any) -> dict[str, Any]:
    q: dict[str, Any] = {
        "verified": {"eq": True},
        "rentable": {"eq": True},
        "rented": {"eq": False},
        "num_gpus": {"eq": 1},
        "cpu_arch": {"eq": "amd64"},
        "cuda_max_good": {"gte": 13.0},  # the worker runs torch 2.14 (CUDA 13 driver)
        "compute_cap": {"gte": 800},  # bf16 training needs Ampere or newer
        "geolocation": {"notin": ["CN"]},  # model and checkpoint downloads come from the Hugging Face Hub
        "reliability2": {"gte": 0.95},
        "order": [["dph_total", "asc"]],
        "type": "on-demand",
        "limit": 64,
    }
    q.update(overrides)
    return q


async def search_offers(q: dict[str, Any] | None = None, *, http: httpx.AsyncClient | None = None,
                        base_delay: float = 0.5) -> list[Offer]:
    """Keyless market search (the public endpoint caps results at 64)."""
    q = q or default_query()
    own = http is None
    http = http or httpx.AsyncClient(timeout=30)
    try:
        r = await _request(http, "GET", f"{API}/bundles/", params={"q": json.dumps(q)}, base_delay=base_delay)
        r.raise_for_status()
        return [Offer.from_api(o) for o in r.json().get("offers", [])]
    finally:
        if own:
            await http.aclose()


class VastClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None, base_delay: float = 0.5):
        self.http = http or httpx.AsyncClient(timeout=60)
        self.headers = {"Authorization": f"Bearer {api_key}"}
        self.base_delay = base_delay

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        r = await _request(self.http, method, f"{API}{path}", headers=self.headers, base_delay=self.base_delay, **kw)
        if r.status_code >= 400:
            raise VastError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    async def search(self, q: dict[str, Any]) -> list[Offer]:
        data = await self._call("POST", "/bundles/", json=q)
        return [Offer.from_api(o) for o in data.get("offers", [])]

    async def create(self, offer_id: int, *, image: str, onstart: str, disk_gb: int, env: dict[str, str],
                     label: str, bid: float | None = None, runtype: str = "ssh_direct",
                     args_str: str | None = None) -> int:
        body: dict[str, Any] = {"image": image, "disk": disk_gb, "env": env,
                                "label": label, "runtype": runtype, "cancel_unavail": True}
        if onstart:
            body["onstart"] = onstart
        if args_str:
            body["args_str"] = args_str
        if bid is not None:
            body["price"] = round(bid, 4)
        data = await self._call("PUT", f"/asks/{offer_id}/", json=body)
        if not data.get("success", True) or "new_contract" not in data:
            raise VastError(f"create failed: {data}")
        return int(data["new_contract"])

    async def show(self, instance_id: int) -> dict[str, Any]:
        data = await self._call("GET", f"/instances/{instance_id}/")
        return data.get("instances", data)

    async def list_mine(self) -> list[dict[str, Any]]:
        r = await _request(self.http, "GET", "https://console.vast.ai/api/v1/instances/", headers=self.headers,
                           base_delay=self.base_delay)
        if r.status_code >= 400:
            raise VastError(f"GET /api/v1/instances/: HTTP {r.status_code} {r.text[:300]}")
        data = r.json()
        return list(data.get("instances", data if isinstance(data, list) else []))

    async def destroy(self, instance_id: int) -> None:
        await self._call("DELETE", f"/instances/{instance_id}/")

    async def stop(self, instance_id: int) -> None:
        await self._call("PUT", f"/instances/{instance_id}/", json={"state": "stopped"})

    async def change_bid(self, instance_id: int, price: float) -> None:
        await self._call("PUT", f"/instances/bid_price/{instance_id}/", json={"client_id": "me", "price": price})

    async def logs(self, instance_id: int, tail: int = 400) -> str:
        data = await self._call("PUT", f"/instances/request_logs/{instance_id}/", json={"tail": str(tail)})
        url = data.get("result_url")
        if not url:
            return ""
        for _ in range(10):
            r = await self.http.get(url)
            if r.status_code == 200:
                return r.text
            await asyncio.sleep(1.5)
        return ""

    async def balance(self) -> float:
        data = await self._call("GET", "/users/current/")
        return float(data.get("credit", 0.0))

    async def aclose(self) -> None:
        await self.http.aclose()
