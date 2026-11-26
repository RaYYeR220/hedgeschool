"""Reference material a run can hand to its faculty's code (read-only).

`vast_offers` is a fresh snapshot of the live Vast.ai marketplace, so a skill
about buying GPUs is taught and examined on real machines and real prices.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from .vast import default_query, search_offers

GPU_GROUPS = [
    ["RTX 3090", "RTX 3090 Ti"], ["RTX 4090"], ["RTX 5090"], ["RTX 4080", "RTX 4080S", "RTX 5080"],
    ["RTX 3060", "RTX 4060 Ti", "RTX 5060 Ti", "RTX 4070", "RTX 5070"], ["A100 SXM4", "A100 PCIE", "A100X"],
    ["H100 SXM", "H100 NVL", "H100 PCIE", "H200", "H200 NVL"], ["L40S", "L40", "RTX 6000Ada", "RTX PRO 6000 S", "RTX PRO 6000 WS"],
    ["A40", "A6000", "RTX A5000", "RTX A4000"], ["B200", "B300", "GB200"],
]


def _country(geo: str) -> str:
    m = re.search(r",\s*([A-Z]{2})\s*$", geo or "")
    return m.group(1) if m else (geo or "??")[-2:].upper()


async def vast_offers_snapshot(per_group: int = 64) -> list[dict[str, Any]]:
    rows: dict[int, dict[str, Any]] = {}
    for names in GPU_GROUPS:
        for kind in ("on-demand", "bid"):
            q = default_query(limit=per_group)
            q.pop("cuda_max_good", None)
            q.pop("reliability2", None)
            q["gpu_name"] = {"in": names}
            q["num_gpus"] = {"gte": 1}
            if kind == "bid":
                q.update({"type": "bid", "order": [["min_bid", "asc"]]})
            try:
                offers = await search_offers(q)
            except Exception:
                continue
            for o in offers:
                rows[o.id] = {"id": str(o.id), "gpu": o.gpu_name, "num_gpus": o.num_gpus, "gpu_memory_gb": round(o.gpu_ram_gb),
                              "price_per_hour": round(o.dph, 4), "min_bid_per_hour": round(o.min_bid, 4) if o.min_bid else None,
                              "reliability": round(o.reliability, 4), "country": _country(o.geolocation),
                              "cuda": o.cuda_max_good, "inet_down_mbps": round(o.inet_down)}
            await asyncio.sleep(0.4)
    return sorted(rows.values(), key=lambda r: (r["gpu"], r["price_per_hour"]))


async def build(name: str, dest: Path) -> dict[str, Any]:
    dest.mkdir(parents=True, exist_ok=True)
    if name == "vast_offers":
        rows = await vast_offers_snapshot()
        (dest / "vast_offers.json").write_text(json.dumps(rows, indent=0), encoding="utf-8")
        gpus = sorted({r["gpu"] for r in rows})
        return {"file": "resources/vast_offers.json", "rows": len(rows), "gpus": gpus,
                "fields": list(rows[0].keys()) if rows else [],
                "note": "a list of real Vast.ai offers fetched at the start of this run"}
    raise ValueError(f"unknown resource {name}")
