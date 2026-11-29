"""Smoke-test the Vast worker end to end on the cheapest suitable interruptible GPU.

    python scripts/smoke_vast.py            # bench mode: image, deps, campus code, model download, timed steps
    python scripts/smoke_vast.py --train    # a 20-step SFT + 4-step GRPO lesson that checkpoints to the Hub

Prints the metrics the worker reported and destroys the instance at the end (or on Ctrl-C).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hedgeschool.campus_backend import VastCampus, parse_metrics  # noqa: E402
from hedgeschool.vast import VastClient, default_query  # noqa: E402


def toy_files(tmp: Path) -> dict[str, Path]:
    tmp.mkdir(parents=True, exist_ok=True)
    rows = [{"prompt": f"Add {a} and {b}. Reply with the number only.", "completion": str(a + b)}
            for a in range(10, 40) for b in range(10, 20)]
    (tmp / "sft.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    (tmp / "grpo.jsonl").write_text("\n".join(json.dumps({"prompt": r["prompt"], "meta": {}}) for r in rows[:40]) + "\n",
                                    encoding="utf-8")
    return {"sft.jsonl": tmp / "sft.jsonl", "grpo.jsonl": tmp / "grpo.jsonl"}


REWARD = '''import re
def reward(prompt, completion, meta):
    a, b = map(int, re.findall(r"\\d+", prompt)[:2])
    m = re.search(r"-?\\d+", completion)
    return float(bool(m) and int(m.group()) == a + b)
'''


async def main(train: bool) -> None:
    client = VastClient(os.environ["VAST_API_KEY"])
    campus = VastCampus(client, os.environ["HF_TOKEN"], os.environ["HS_HF_NAMESPACE"])
    q = default_query(limit=20)
    q.update({"type": "bid", "order": [["min_bid", "asc"]], "gpu_name": {"in": ["RTX 3090", "RTX 4090", "RTX A5000"]},
              "inet_down": {"gte": 500}, "gpu_ram": {"gte": 16 * 1024}})
    offers = await client.search(q)
    o = offers[0]
    bid = round((o.min_bid or o.dph) * 1.15, 4)
    print(f"offer {o.id} {o.gpu_name} {o.geolocation} min_bid {o.min_bid} -> bid {bid}")
    run_id = "smoke-" + time.strftime("%m%d-%H%M")
    files = toy_files(ROOT / "runs" / run_id / "bundle")
    bundle = {"student": "Qwen/Qwen3.5-0.8B", "sft": {"rows": "sft.jsonl", "steps": 20 if train else 0, "lr": 2e-4, "batch": 8},
              "grpo": {"prompts": "grpo.jsonl", "reward_code": REWARD, "steps": 4 if train else 0, "num_generations": 4,
                       "lr": 5e-6, "max_completion_tokens": 8}, "lora": {"r": 16, "alpha": 32}, "ckpt_every": 10}
    offer = {"offer_id": o.id, "gpu_name": o.gpu_name, "where": o.geolocation, "price_per_hour": bid}
    t0 = time.time()
    if train:
        job = await campus.launch(run_id, bundle, files, offer=offer, bid=bid, interruptible=True, resume=False)
        iid = job["instance_id"]
    else:
        iid = await campus.bench(run_id, bundle, files, offer, bid)
    print("instance", iid)
    try:
        seen = 0
        while time.time() - t0 < 40 * 60:
            await asyncio.sleep(20)
            info = await client.show(iid)
            text = ""
            try:
                text = await client.logs(iid)
            except Exception as exc:
                print("  logs error", exc)
            ms = parse_metrics(text)
            for m in ms[seen:]:
                print("  ", json.dumps(m)[:200])
            seen = len(ms)
            print(f"  t+{int(time.time() - t0)}s status={info.get('actual_status')} msg={str(info.get('status_msg'))[:80]}")
            if any(m.get("phase") in ("bench", "done", "exit") for m in ms):
                break
        if not text:
            print("no log text yet")
        else:
            print("--- log tail ---\n" + "\n".join(text.splitlines()[-15:]))
    finally:
        await client.destroy(iid)
        print(f"destroyed {iid} after {(time.time() - t0) / 60:.1f} min")
        await client.aclose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", action="store_true")
    asyncio.run(main(ap.parse_args().train))
