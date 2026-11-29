"""Render every number in README.md from the exported runs, so nothing is typed by hand.

    python scripts/render_results.py            # rewrites the block between the RESULTS markers
    python scripts/render_results.py --check    # exits 1 if README.md is out of date

Reads web/public/runs/*/summary.json (written by export_run.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "web" / "public" / "runs"
README = ROOT / "README.md"
BEGIN, END = "<!-- RESULTS:BEGIN -->", "<!-- RESULTS:END -->"

ROWS = [
    ("always the most common answer", "always the most common answer (control)"),
    ("base", "Qwen3.5-0.8B, as released"),
    ("base+3shot", "Qwen3.5-0.8B with 3 solved examples in the prompt"),
    ("reference", "Qwen3.8-27B (34x larger)"),
    ("reference+3shot", "Qwen3.8-27B with 3 solved examples"),
    ("graduate", "Qwen3.5-0.8B after its lesson"),
]


def pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def run_block(s: dict) -> str:
    sc = dict(s["scores"])
    sc["always the most common answer"] = s["exam"].get("always_most_common_rate")
    r = s.get("receipt", {})
    machines = ", ".join(f"{m['gpu_name']} ({m['where']}, ${m['price_per_hour']:.3f}/h"
                         f"{', interruptible' if m.get('interruptible') else ''})" for m in s.get("machines", []))
    lines = [f"### {s['skill']}", "", f"> {s['request']}", "",
             f"Run `{s['run_id']}` · {datetime.fromtimestamp(s['started'], timezone.utc):%Y-%m-%d %H:%M} UTC · "
             f"{s['events']} logged events · chain head `{s['chain_head'][:16]}…`", "",
             "| Sat the hidden exam (" + str(s["exam"].get("n", "?")) + " items) | Score |", "|---|---|"]
    for key, label in ROWS:
        if key in sc and sc[key] is not None:
            lines.append(f"| {label} | {pct(sc[key])} |")
    de = s.get("double_entry", [])
    moves = len(s.get("machines", [])) - 1
    drills = s.get("drills", 0)
    names = {"vast.gpu": "lesson GPU time on Vast", "vast.brains": "faculty server on Vast",
             "llm": "hosted 27B reference exam and tokens"}
    moved = (f"; moved machine {moves} time(s)" + (" (owner eviction drill)" if drills else "")) if moves > 0 else ""
    lines += ["", "- Double entry (two independently written graders): " +
              " → ".join(f"{pct(d['agreement'])}" for d in de) + " agreement" +
              (f" over {len(de)} rounds" if len(de) > 1 else "") + ".",
              f"- Exam controls: gold answers pass {pct(s['exam'].get('gold_pass_rate'))}, shuffled answers pass "
              f"{pct(s['exam'].get('shuffled_pass_rate'))}.",
              f"- Taught on: {machines or '–'}{moved}.",
              "- Spent: " + ", ".join(f"{names.get(k, k)} ${v:.2f}" for k, v in sorted(r.get("by_source", {}).items())) +
              f" (total ${r.get('spent_usd', 0):.2f}; Vast bills each host's network traffic separately, see CLAIMS.md).",
              f"- Sign-offs asked: {len(s.get('signoffs', []))}; tool calls refused: {s.get('denied_tool_calls', 0)}.",
              ""]
    return "\n".join(lines)


def render() -> str:
    summaries = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RUNS.glob("*/summary.json"))]
    if not summaries:
        return "_No exported runs yet._\n"
    return "\n".join(run_block(s) for s in summaries)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    text = README.read_text(encoding="utf-8")
    if BEGIN not in text:
        sys.exit("README.md has no RESULTS markers")
    head, rest = text.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    new = f"{head}{BEGIN}\n{render()}{END}{tail}"
    if a.check:
        sys.exit(0 if new == text else 1)
    README.write_text(new, encoding="utf-8")
    print("README results updated")


if __name__ == "__main__":
    main()
