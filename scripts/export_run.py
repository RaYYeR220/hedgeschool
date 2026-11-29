"""Publish a finished run for the web viewer and the docs.

    python scripts/export_run.py runs/<run_id> [--out web/public/runs]

Writes <out>/<run_id>/log.jsonl (the full hash-chained log, exam included now that it has
been sat), summary.json (scores, controls, receipt) and samples.json (exam items with every
model's answer). Refuses to export a run whose chain does not verify.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hedgeschool.log import verify_lines  # noqa: E402


def load_jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--out", default=str(ROOT / "web" / "public" / "runs"))
    ap.add_argument("--samples", type=int, default=24)
    a = ap.parse_args()
    run = Path(a.run_dir)
    lines = [x for x in (run / "log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    ok, bad = verify_lines(lines)
    if not ok:
        sys.exit(f"chain broken at event {bad}; not exporting")
    events = [json.loads(x) for x in lines]
    kinds = lambda k: [e for e in events if e["kind"] == k]  # noqa: E731
    start = kinds("run.start")[0]
    receipt = (kinds("receipt") or [{"payload": {}}])[-1]["payload"]
    out = Path(a.out) / run.name
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(run / "log.jsonl", out / "log.jsonl")

    syllabus = (kinds("syllabus") or [{"payload": {}}])[-1]["payload"]
    summary = {
        "run_id": run.name,
        "request": start["payload"]["request"],
        "student": start["payload"].get("student"),
        "faculty_models": start["payload"].get("models"),
        "started": start["ts"],
        "finished": events[-1]["ts"],
        "events": len(events),
        "chain_head": events[-1]["hash"],
        "skill": syllabus.get("skill_name"),
        "syllabus": syllabus,
        "syllabus_revisions": len(kinds("syllabus")),
        "double_entry": [{k: e["payload"].get(k) for k in ("agreement", "n_pairs", "passed")} for e in kinds("double_entry")],
        "exam": (kinds("exam.sealed") or [{"payload": {}}])[-1]["payload"],
        "scores": {e["payload"]["who"]: e["payload"]["accuracy"] for e in kinds("exam.sat")},
        "train": [e["payload"] for e in kinds("train.metric")],
        "machines": [e["payload"] for e in kinds("campus.launch")],
        "evictions": len(kinds("lesson.evicted")),
        "drills": len(kinds("drill.evict")),
        "signoffs": [{"reason": e["payload"]["reason"], "est_usd": e["payload"]["est_usd"]} for e in kinds("approval.request")],
        "denied_tool_calls": len(kinds("tool.denied")),
        "graduate_sha256": (kinds("graduate.frozen") or [{"payload": {}}])[-1]["payload"].get("sha256"),
        "receipt": receipt,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")

    items = {x["id"]: x for x in load_jsonl(run / "exam" / "items.jsonl")}
    answers = {}
    for f in sorted((run / "exam").glob("answers-*.jsonl")):
        who = f.stem.removeprefix("answers-")
        answers[who] = {r["id"]: r for r in load_jsonl(f)}
    samples = []
    for qid in list(items)[: a.samples]:
        row = {"id": qid, "prompt": items[qid]["prompt"], "answer": items[qid]["answer"], "by": {}}
        for who, rows in answers.items():
            if qid in rows:
                row["by"][who] = {"completion": rows[qid]["completion"][:300], "score": rows[qid]["score"]}
        samples.append(row)
    (out / "samples.json").write_text(json.dumps(samples, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"exported {run.name}: {len(events)} events, head {events[-1]['hash'][:12]}..., scores {summary['scores']}")


if __name__ == "__main__":
    main()
