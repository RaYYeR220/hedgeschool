"""Development run on this machine's GPU (LocalCampus). Sign-offs are answered automatically:
never use this for a run that rents anything."""
import asyncio
import os
import sys
import time

os.environ.setdefault("HS_CAMPUS", "local")
from hedgeschool.wiring import make_school  # noqa: E402


async def main(request: str, resources: list[str]) -> None:
    run_id = "dev-" + time.strftime("%m%d-%H%M%S")
    school = make_school(run_id, cap_usd=3.0)
    school.resources = resources
    if os.environ.get("HS_NO_REFERENCE"):
        school.reference = None

    async def approver():
        while True:
            for p in school.queue.pending():
                school.queue.resolve(p["id"], approved=True, by="dev-auto")
            await asyncio.sleep(0.5)

    task = asyncio.create_task(approver())
    t0 = time.time()
    try:
        receipt = await school.run(request)
        print("RECEIPT", receipt)
    finally:
        task.cancel()
        print(f"run={run_id} spent=${school.ledger.spent():.4f} wall={time.time() - t0:.0f}s")


asyncio.run(main(sys.argv[1], sys.argv[2:]))
