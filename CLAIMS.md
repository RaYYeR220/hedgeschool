# Claims and how to check them

Every public number about Hedgeschool, tagged by how you can check it.

- **REPRODUCIBLE**: run the command and get the same result.
- **VERIFIED-LIVE**: an artifact you can open (a run log, a Hub repo, a Vast instance id).
- **MODELED**: an estimate, labelled as such.
- **NOT-CLAIMED**: things we deliberately do not claim.

## The lessons (both ran on Vast.ai)

| Claim | Tier | Evidence |
|---|---|---|
| Lesson A taught Qwen3.5-0.8B to pick the cheapest Vast offer that meets a job's needs: 5.5% → **85%** on a sealed 200-item exam | VERIFIED-LIVE | `web/public/runs/20261129-161933-43f2/` (`log.jsonl`, `summary.json`); replay at https://hedgeschool.vercel.app/lessons/20261129-161933-43f2 |
| On the same exam the student with three solved examples scored 19.5% and Qwen3.8-27B scored 99.5% | VERIFIED-LIVE | `exam.sat` events in the same log |
| Lesson A trained on an interruptible RTX 3090 in Quebec at a $0.0787/h bid; 800 SFT + 100 GRPO steps took 1,025 s | VERIFIED-LIVE | `campus.launch` and `train.metric` (`phase: done`) events; Vast instance 63190696 |
| The faculty (Dean, Examiner, Tutor, Bursar) ran on Inkling 2 Mini served by llama.cpp on our own RTX 4090 rented on Vast | VERIFIED-LIVE | `run.start` lists the models; `ledger.charge` events with source `vast.brains` |
| A person approved every rental; one benchmark request was denied by that person, and earlier requests nobody answered expired as refusals | VERIFIED-LIVE | `approval.request` / `approval.resolved` / `approval.timeout` / `tool.denied` events (lesson A and run `20261129-063149-cedb`) |
| The graduate of lesson A is public and runs in a browser | VERIFIED-LIVE | https://huggingface.co/Rayyer220/hedgeschool-gpu-shopper and https://hedgeschool.vercel.app/graduate/20261129-161933-43f2 |
| Lesson B taught casual date phrases → YYYY-MM-DD: 0.5% → **43%** on its sealed exam (Qwen3.8-27B: 86%) | VERIFIED-LIVE | `web/public/runs/20261129-170913-6019/`; graduate at https://huggingface.co/Rayyer220/hedgeschool-dates |
| Lesson B moved machines mid-lesson: owner eviction drill at SFT step 1269, the newest checkpoint on the Hub was step 800, a second RTX 3090 continued from step 801 | VERIFIED-LIVE | `drill.evict`, `instance.evicted`, `lesson.evicted` and the second `campus.launch` (`resume: true`) in the log. The lesson's public Hub repo [hedgeschool-20261129-170913-6019](https://huggingface.co/Rayyer220/hedgeschool-20261129-170913-6019/commits/main) shows `sft step 800` at 17:17:47 UTC, the drill at 17:20:04, and the next checkpoint, `sft step 850`, at 17:27:29 from the second machine. Timing in the log agrees: the first machine took 283 s from launch to step 1; the second took 550 s from launch to its first logged step, which fits re-running 469 steps at 0.41 s each (about 190 s) and not 1,269 (about 520 s). |
| The school's log of lesson B leaves out the second machine's start events and its repeated steps 801 to 1269 | VERIFIED-LIVE | The school then de-duplicated metrics by phase and step only, so repeated steps looked like duplicates. Fixed in commit `80a8c65` (the key now includes the machine's job); lesson B was already running on the old code. |
| The graduate's weights were hashed into the log before it saw the exam | REPRODUCIBLE | `graduate.frozen` precedes the graduate's `exam.sat`; `scripts/finish_run.py` re-hashes the adapter and refuses to grade on a mismatch |

## The mechanisms

| Claim | Tier | Evidence |
|---|---|---|
| Logs cannot be edited after the fact without detection | REPRODUCIBLE | `uv run hedgeschool verify web/public/runs/<run>/log.jsonl`; the same check runs in the browser (`web/lib/chain.ts`) |
| The Tutor's code cannot read the exam | REPRODUCIBLE | `tests/test_school_flow.py::test_tutor_cannot_read_exam`, `tests/test_sandbox.py::test_protected_path_read_blocked` |
| Two independently written graders must agree on ≥ 98% of 720 pairs before an exam is sealed | REPRODUCIBLE | `src/hedgeschool/skillcode.py::double_entry`, `tests/test_skillcode.py` |
| A lesson moved to another machine resumes from its last checkpoint on the Hub | VERIFIED-LIVE | `scripts/drill_vast.py` on two RTX 3090s (checkpoint at step 40, second machine continued at 41); dates lesson: owner `drill.evict` at step 1269; checkpoints upload in the background, so the newest one on the Hub was step 800 and 469 steps were repeated |
| Spend is capped per run and every rented instance is destroyed at the cap, when idle or when stuck | REPRODUCIBLE | `tests/test_vast.py` (watchdog tests), `src/hedgeschool/vast/watchdog.py` |

## What the receipt does and does not include

The receipt charges GPU time at the price per hour Vast quotes for each instance, the faculty server's time (split between lessons that shared it), and token costs for the hosted 27B reference model. **Vast also bills each host's network traffic separately** (per TB uploaded and downloaded). That is not in the receipt. For lesson A, Vast's invoice shows about $0.37 of traffic on the training host (checkpoint uploads) on top of $0.031 of GPU time. The Bursar now skips hosts that charge more than $10 per TB and checkpoints every 50 steps.

## The whole build on Vast

| Claim | Tier | Evidence |
|---|---|---|
| 6.43 GPU-hours on Vast, $2.19 of GPU time and $2.34 of traffic and storage, failed runs included | VERIFIED-LIVE | the account's Vast invoices (`vastai show invoices`), instance by instance |

## NOT-CLAIMED

- That the graduate beats Qwen3.8-27B. On both skills the 27B model scored higher (99.5% vs 85%, 86% vs 43%). The claim is how far a 0.8B student gets, for how little, at a size that runs in a browser tab.
- That the faculty's own decisions are always good. The Bursar's first-choice offers sometimes vanished before the rental went through; the log shows each failed attempt.
- That the benchmark tool worked in the recorded lessons. It failed on a race in our upload code (fixed afterwards); the person denied it once to avoid the bug.
- A GRPO reward curve for the two Vast lessons. Both ran 100 GRPO steps (the `done` event and the GRPO checkpoint events are in the logs), but the per-step rewards never reached the school's log from the rented machines, so the replay shows no curve.
- That outbids happened naturally during these lessons. The relocation was an owner-triggered eviction drill, logged as `drill.evict`.
