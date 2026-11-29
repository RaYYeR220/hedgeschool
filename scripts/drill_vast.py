"""Eviction drill on real Vast machines: a lesson is stopped mid-way and must resume elsewhere at its step.

    python scripts/drill_vast.py

1. rents the cheapest suitable interruptible GPU and starts a toy lesson that checkpoints every 10 steps;
2. once a checkpoint has reached the Hub, stops that machine (as a higher bid would);
3. rents a different machine for the same lesson and checks the first step it reports is past the checkpoint.
Both machines are destroyed at the end.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from smoke_vast import REWARD, toy_files  # noqa: E402

from hedgeschool.campus_backend import VastCampus, parse_metrics  # noqa: E402
from hedgeschool.vast import VastClient, default_query  # noqa: E402


async def cheapest(client: VastClient, exclude: set[int]) -> dict:
    q = default_query(limit=30)
    q.update({"type": "bid", "order": [["min_bid", "asc"]], "gpu_name": {"in": ["RTX 3090", "RTX 4090", "RTX A5000"]},
              "inet_down": {"gte": 500}, "gpu_ram": {"gte": 16 * 1024}})
    for o in await client.search(q):
        if o.machine_id not in exclude:
            bid = round((o.min_bid or o.dph) * 1.15, 4)
            return {"offer_id": o.id, "gpu_name": o.gpu_name, "where": o.geolocation, "price_per_hour": bid,
                    "machine_id": o.machine_id}
    raise SystemExit("no offer")


async def wait_for(client: VastClient, iid: int, pred, limit_s: int = 1500) -> list[dict]:
    t0 = time.time()
    while time.time() - t0 < limit_s:
        await asyncio.sleep(20)
        try:
            ms = parse_metrics(await client.logs(iid))
        except Exception:
            continue
        if pred(ms):
            return ms
    raise TimeoutError(f"instance {iid}: condition not met in {limit_s}s")


async def main() -> None:
    client = VastClient(os.environ["VAST_API_KEY"])
    campus = VastCampus(client, os.environ["HF_TOKEN"], os.environ["HS_HF_NAMESPACE"])
    run_id = "drill-" + time.strftime("%m%d-%H%M")
    files = toy_files(ROOT / "runs" / run_id / "bundle")
    bundle = {"student": "Qwen/Qwen3.5-0.8B", "sft": {"rows": "sft.jsonl", "steps": 120, "lr": 2e-4, "batch": 8},
              "grpo": {"prompts": "grpo.jsonl", "reward_code": REWARD, "steps": 0}, "lora": {"r": 16, "alpha": 32},
              "ckpt_every": 10}
    made: list[int] = []
    try:
        a = await cheapest(client, set())
        job1 = await campus.launch(run_id, bundle, files, offer=a, bid=a["price_per_hour"], interruptible=True, resume=False)
        made.append(job1["instance_id"])
        print("machine A", job1["instance_id"], a["gpu_name"], a["where"], flush=True)
        ms = await wait_for(client, job1["instance_id"],
                            lambda ms: any(m.get("phase") == "upload" and "sft step" in str(m.get("msg")) and
                                           int(str(m.get("msg")).split()[-1]) >= 20 for m in ms))
        uploaded = max(int(str(m["msg"]).split()[-1]) for m in ms if m.get("phase") == "upload" and "sft step" in str(m.get("msg")))
        print("checkpoint on the Hub at step", uploaded, "- stopping machine A", flush=True)
        await client.stop(job1["instance_id"])
        await asyncio.sleep(25)
        print("machine A status:", (await client.show(job1["instance_id"])).get("actual_status"), flush=True)
        b = await cheapest(client, {a["machine_id"]})
        job2 = await campus.launch(run_id, bundle, files, offer=b, bid=b["price_per_hour"], interruptible=True, resume=True)
        made.append(job2["instance_id"])
        print("machine B", job2["instance_id"], b["gpu_name"], b["where"], flush=True)
        ms2 = await wait_for(client, job2["instance_id"], lambda ms: any(m.get("phase") == "sft" and m.get("step") for m in ms))
        first = min(m["step"] for m in ms2 if m.get("phase") == "sft" and m.get("step"))
        print(json.dumps({"checkpoint_step": uploaded, "first_step_on_B": first, "resumed": first > uploaded - 10}), flush=True)
    finally:
        for iid in made:
            try:
                await client.destroy(iid)
                print("destroyed", iid, flush=True)
            except Exception as exc:
                print("destroy failed", iid, exc, flush=True)
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
