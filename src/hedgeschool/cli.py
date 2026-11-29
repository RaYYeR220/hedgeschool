"""Command line: run the school, watch a run, sign off, verify a log, look at the market."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

DEFAULT_SERVER = os.environ.get("HEDGESCHOOL_SERVER", "http://127.0.0.1:8765")


def _owner_headers() -> dict[str, str]:
    tok = os.environ.get("HEDGESCHOOL_OWNER_TOKEN")
    if not tok:
        sys.exit("set HEDGESCHOOL_OWNER_TOKEN")
    return {"X-Owner-Token": tok}


def cmd_serve(a: argparse.Namespace) -> None:
    import uvicorn

    from .server import create_app
    from .wiring import make_school

    uvicorn.run(create_app(make_school), host=a.host, port=a.port, log_level="warning")


def cmd_enroll(a: argparse.Namespace) -> None:
    r = httpx.post(f"{a.server}/api/enroll", json={"request": a.request, "cap_usd": a.cap, "resources": a.resource or []},
                   headers=_owner_headers())
    r.raise_for_status()
    print(r.json()["run_id"])


def cmd_decide(a: argparse.Namespace, approved: bool) -> None:
    r = httpx.post(f"{a.server}/api/runs/{a.run}/approvals/{a.id}", json={"approved": approved}, headers=_owner_headers())
    print(r.status_code, r.text)


def cmd_evict(a: argparse.Namespace) -> None:
    r = httpx.post(f"{a.server}/api/runs/{a.run}/drill/evict", headers=_owner_headers(), timeout=60)
    print(r.status_code, r.text)


def cmd_watch(a: argparse.Namespace) -> None:
    with httpx.stream("GET", f"{a.server}/api/runs/{a.run}/events", timeout=None,
                      headers=_owner_headers() if os.environ.get("HEDGESCHOOL_OWNER_TOKEN") else {}) as r:
        for line in r.iter_lines():
            if not line.startswith("data: "):
                continue
            e = json.loads(line[6:])
            p = e["payload"]
            if e["kind"] == "approval.request":
                print(f"\n>>> SIGN-OFF {p['id']}: {p['reason']}  (hedgeschool approve {a.run} {p['id']})\n")
            else:
                text = p.get("say") or json.dumps(p, ensure_ascii=False)[:200]
                print(f"#{e['seq']:>4} {e['actor']:<9} {e['kind']:<18} {text}")


def cmd_verify(a: argparse.Namespace) -> None:
    from .log import verify_lines

    lines = [x for x in Path(a.path).read_text(encoding="utf-8").splitlines() if x.strip()]
    ok, bad = verify_lines(lines)
    if ok:
        head = json.loads(lines[-1])["hash"] if lines else "-"
        print(f"ok  {len(lines)} events  head {head}")
        return
    print(f"BROKEN at event {bad} of {len(lines)}")
    sys.exit(1)


def cmd_market(a: argparse.Namespace) -> None:
    from .vast import default_query, search_offers

    q = default_query()
    if a.interruptible:
        q.update({"type": "bid", "order": [["min_bid", "asc"]]})
    offers = asyncio.run(search_offers(q))
    for o in offers[: a.n]:
        price = o.min_bid if a.interruptible and o.min_bid else o.dph
        print(f"{o.id:>10}  {o.gpu_name:<16} {o.gpu_ram_gb:>5.0f}GB  ${price:.3f}/h  rel {o.reliability:.3f}  {o.geolocation}")


def main() -> None:
    p = argparse.ArgumentParser(prog="hedgeschool")
    p.add_argument("--server", default=DEFAULT_SERVER)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("enroll")
    s.add_argument("request")
    s.add_argument("--cap", type=float, default=3.0)
    s.add_argument("--resource", action="append", help="reference material for the faculty, e.g. vast_offers")
    s.set_defaults(fn=cmd_enroll)
    for name, val in (("approve", True), ("deny", False)):
        s = sub.add_parser(name)
        s.add_argument("run")
        s.add_argument("id")
        s.set_defaults(fn=lambda a, v=val: cmd_decide(a, v))
    s = sub.add_parser("evict", help="eviction drill: stop the lesson's machine as if it were outbid")
    s.add_argument("run")
    s.set_defaults(fn=cmd_evict)
    s = sub.add_parser("watch")
    s.add_argument("run")
    s.set_defaults(fn=cmd_watch)
    s = sub.add_parser("verify")
    s.add_argument("path")
    s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("market")
    s.add_argument("--interruptible", action="store_true")
    s.add_argument("-n", type=int, default=15)
    s.set_defaults(fn=cmd_market)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
