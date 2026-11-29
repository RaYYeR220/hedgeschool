"""Finish a run whose lesson completed but whose process stopped before the exam hall.

    python scripts/finish_run.py runs/<run_id>

Rebuilds the run from its own log, checks the graduate on disk still hashes to the value
frozen in the log, then sits the sealed exam and writes the receipt into the same chain.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hedgeschool.campus_backend import LocalEvaluator  # noqa: E402
from hedgeschool.school import School, SchoolConfig  # noqa: E402


class _Off:
    name = "vast"


def adapter_hash(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in path.rglob("*") if x.is_file()):
        h.update(p.relative_to(path).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


async def main(run_dir: Path) -> None:
    run_id = run_dir.name
    events = [json.loads(x) for x in (run_dir / "log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    start = next(e for e in events if e["kind"] == "run.start")["payload"]
    frozen = [e for e in events if e["kind"] == "graduate.frozen"]
    if not frozen:
        sys.exit("this run never froze a graduate; nothing to finish")
    school = School(run_id, run_dir.parent, SchoolConfig(cap_usd=start["cap_usd"], student=start["student"]),
                    llm_for=lambda role: None, campus=_Off(),
                    evaluator=LocalEvaluator(start["student"], run_dir / "exam" / "hall"))
    school.state["syllabus"] = [e for e in events if e["kind"] == "syllabus"][-1]["payload"]
    school.state["graduate_sha256"] = frozen[-1]["payload"]["sha256"]
    for e in events:
        if e["kind"] == "campus.launch":
            p = e["payload"]
            school.jobs.append({"offer": {"gpu_name": p["gpu_name"], "where": p["where"]},
                                "price_per_hour": p["price_per_hour"], "interruptible": p["interruptible"],
                                "backend": p["backend"]})
    adapter = run_dir / "graduate"
    actual = adapter_hash(adapter)
    if actual != school.state["graduate_sha256"]:
        sys.exit(f"graduate on disk ({actual[:12]}) does not match the frozen hash; refusing to grade it")
    school.log.append("school", "run.resumed", {"reason": "the lesson had finished and the graduate was frozen; "
                                                          "the process stopped during cleanup, before the exam hall",
                                                "graduate_sha256": actual})
    grad = await school.sit_exam("graduate", adapter)
    receipt = await school._receipt(grad)
    print(json.dumps(receipt["scores"]), receipt["spent_usd"])


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    asyncio.run(main(Path(sys.argv[1])))
