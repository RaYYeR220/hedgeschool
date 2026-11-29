"""Serve the faculty's model from our own GPU on Vast (llama.cpp, OpenAI-compatible, key-protected).

    python scripts/brains_on_vast.py up      # rents one GPU, waits until the model answers, prints env lines
    python scripts/brains_on_vast.py down    # destroys it

The faculty then runs with HS_LLM_PROVIDER=vast, HS_VAST_LLM_URL=http://<ip>:<port>/v1 and
HS_VAST_LLM_KEY=<printed key>. State is kept in runs/.brains.json.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import secrets
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hedgeschool.vast import VastClient, default_query  # noqa: E402

print = functools.partial(print, flush=True)  # noqa: A001 - progress must reach the log as it happens

STATE = ROOT / "runs" / ".brains.json"
IMAGE = "ghcr.io/ggml-org/llama.cpp:server-cuda"
MODEL = os.environ.get("HS_BRAINS_GGUF", "ggml-org/Inkling-2-Mini-GGUF:IQ4_NL")
PORT = 8000


def args(key: str) -> str:
    return (f"-hf {MODEL} --host 0.0.0.0 --port {PORT} -ngl 99 -c 65536 --parallel 4 --jinja "
            f"--api-key {key} --no-webui")


async def up() -> None:
    client = VastClient(os.environ["VAST_API_KEY"])
    q = default_query(limit=30)
    q.pop("compute_cap", None)
    q.update({"gpu_name": {"in": ["RTX 4090", "RTX 5090", "RTX PRO 6000 S", "RTX PRO 6000 WS", "L40S"]},
              "gpu_ram": {"gte": 23 * 1024}, "inet_down": {"gte": 500}, "direct_port_count": {"gte": 1},
              "reliability2": {"gte": 0.98}, "cuda_max_good": {"gte": 12.8},
              # hosts with a clean route to the Hugging Face CDN
              "geolocation": {"in": os.environ.get("HS_BRAINS_REGIONS", "US,CA,DE,FR,NL,GB,SE,FI,NO,BE,DK,CH,IE").split(",")}})
    offers = await client.search(q)
    if not offers:
        sys.exit("no suitable offer right now")
    o = offers[0]
    key = secrets.token_hex(16)
    print(f"renting {o.gpu_name} #{o.id} in {o.geolocation} at ${o.dph:.3f}/h (on-demand)")
    # runtype=args keeps llama.cpp's own entrypoint; the server flags go in args_str
    iid = await client.create(o.id, image=IMAGE, onstart="", disk_gb=40,
                              env={f"-p {PORT}:{PORT}": "1", "HF_TOKEN": os.environ.get("HF_TOKEN", "")},
                              label="hedgeschool:brains", runtype="args", args_str=args(key))
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps({"instance_id": iid, "key": key, "offer": o.model_dump(), "t": time.time()}))
    print("instance", iid, "- waiting for it to run and load the model (several minutes)")
    url = None
    for _ in range(120):
        await asyncio.sleep(15)
        info = await client.show(iid)
        status = info.get("actual_status")
        ip, ports = info.get("public_ipaddr"), info.get("ports") or {}
        mapped = (ports.get(f"{PORT}/tcp") or [{}])[0].get("HostPort")
        print(f"  status={status} ip={ip} port={mapped}")
        if status == "running" and ip and mapped:
            url = f"http://{ip.strip()}:{mapped}"
            try:
                r = httpx.get(f"{url}/health", timeout=10)
                if r.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
    if not url:
        sys.exit("brains did not come up; run `down` to clean up")
    STATE.write_text(json.dumps({"instance_id": iid, "key": key, "url": url, "offer": o.model_dump(), "t": time.time()}))
    print(f"\nexport HS_LLM_PROVIDER=vast HS_VAST_LLM_URL={url}/v1 HS_VAST_LLM_KEY={key} "
          f"HS_VAST_LLM_MODEL=inkling-2-mini HS_BRAINS_DPH={o.dph}")
    await client.aclose()


async def down() -> None:
    st = json.loads(STATE.read_text())
    client = VastClient(os.environ["VAST_API_KEY"])
    await client.destroy(st["instance_id"])
    print("destroyed", st["instance_id"], f"after {(time.time() - st['t']) / 60:.1f} min")
    STATE.unlink()
    await client.aclose()


if __name__ == "__main__":
    asyncio.run({"up": up, "down": down}[sys.argv[1]]())
