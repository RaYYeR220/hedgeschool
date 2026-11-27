# Hedgeschool web

The site for Hedgeschool: the landing page, lesson replays, the graduate running in the browser, and a log verifier.

```bash
npm install
npm run dev      # http://localhost:3000
npm run build && npm run start
```

## Data

Everything is rendered from files in `public/`, never from numbers written into the pages.

| Path | What it is |
|---|---|
| `public/runs/index.json` | the run ids to publish, e.g. `["fixture-dates"]` |
| `public/runs/<id>/log.jsonl` | the hash-chained event log, one JSON event per line |
| `public/runs/<id>/summary.json` | scores, controls, double entry, machines, receipt, training metrics |
| `public/runs/<id>/samples.json` | exam items with every model's recorded answer |
| `public/data/offers.json` | the Vast offer snapshot the hero globe draws |

`scripts/export_run.py` in the repository root writes the three run files. Add the id to `index.json` and rebuild.

- `lib/chain.ts` re-hashes a log byte for byte, the same way `hedgeschool verify` does.
- `lib/replay.ts` turns a log into a timeline and folds events into what the lesson page draws.
- `lib/graduates.ts` maps a run id to the GGUF the graduate page loads.

## Pages

- `/` the claim, the globe, how a lesson runs, why the numbers hold, the latest result
- `/lessons` every exported run
- `/lessons/[id]` the replay: chain check, transport, faculty lanes, sign-offs, budget, market, machines, double entry, sealed exam, curves, exam board, checks, receipt, log
- `/graduate/[run]` the graduate in the browser via wllama (WebGPU, CPU fallback); this route alone is cross-origin isolated (see `next.config.ts`)
- `/verify` drop or paste a log, or tamper with the sample to see which link breaks

## Live runs

Set `NEXT_PUBLIC_SCHOOL_API` to a running `hedgeschool serve` (for example `http://localhost:8765`) and the lesson page offers to follow `/api/runs/<id>/events` over server-sent events.
