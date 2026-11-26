"""Run the school up to a sealed exam (no GPU): syllabus, exam, lessons, double entry, seal."""
import asyncio
import json
import sys
import time
from pathlib import Path

from hedgeschool.llm import LLM
from hedgeschool.school import School, SchoolConfig


class NoCampus:
    name = "none"


async def main(request: str, model: str) -> None:
    run_id = "dry-" + time.strftime("%H%M%S")
    school = School(run_id, Path("runs"), SchoolConfig(exam_n=200, probe_n=60), resources=sys.argv[3:] or None,
                    llm_for=lambda role: LLM.from_env(model), campus=NoCampus(), evaluator=None)
    t0 = time.time()
    try:
        await school._load_resources()
        await school._syllabus_and_code(request)
        info = school.exam.seal(200)
        print("SEALED", info)
    finally:
        for e in school.log.events():
            p = {k: v for k, v in e.payload.items()}
            print(f"#{e.seq:>3} {e.actor:<9} {e.kind:<20} {json.dumps(p, ensure_ascii=False)[:300]}")
        print(f"spent ${school.ledger.spent():.4f} in {time.time()-t0:.0f}s run={run_id}")


asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "inkling-2-mini"))
