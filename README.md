# Hedgeschool

**Type one line. Four open-model teachers write a hidden exam, rent the cheapest GPU on Vast.ai, teach a 0.8B model the skill, and grade it against a model 34× its size. You sign off on every dollar.**

Irish hedge schools taught in whatever barn was free and moved on when they were found. Hedgeschool teaches on whatever GPU is cheapest on the Vast marketplace right now, and when a higher bid takes the machine, the lesson saves its place and carries on somewhere else.

<!-- RESULTS:BEGIN -->
### vast_gpu_shopping

> Teach a model to shop for a GPU on the Vast.ai marketplace: given a training job's needs (minimum GPU memory in GB, maximum price per hour, minimum reliability) and 4 to 10 marketplace offers, reply with the id of the cheapest offer that meets every requirement, or NONE if no offer does.

Run `20261129-161933-43f2` · 2026-11-29 15:19 UTC · 969 logged events · chain head `6f7df2a391d622f0…`

| Sat the hidden exam (200 items) | Score |
|---|---|
| always the most common answer (control) | 12.0% |
| Qwen3.5-0.8B, as released | 5.5% |
| Qwen3.5-0.8B with 3 solved examples in the prompt | 19.5% |
| Qwen3.8-27B (34x larger) | 99.5% |
| Qwen3.8-27B with 3 solved examples | 99.5% |
| Qwen3.5-0.8B after its lesson | 85.0% |

- Double entry (two independently written graders): 100.0% agreement.
- Exam controls: gold answers pass 100.0%, shuffled answers pass 2.0%.
- Taught on: RTX 3090 (Quebec, CA, $0.079/h, interruptible).
- Spent: hosted 27B reference exam and tokens $1.95, faculty server on Vast $0.16, lesson GPU time on Vast $0.03 (total $2.14; Vast bills each host's network traffic separately, see CLAIMS.md).
- Sign-offs asked: 2; tool calls refused: 1.

### casual_date_resolution

> Teach a model to resolve casual date phrases: given today's date (with weekday) and a phrase like 'the second Tuesday after next month starts' or 'three working days before the 1st of next month', reply with the exact calendar date in YYYY-MM-DD.

Run `20261129-170913-6019` · 2026-11-29 16:09 UTC · 2240 logged events · chain head `1e92c575bdd14e2a…`

| Sat the hidden exam (200 items) | Score |
|---|---|
| always the most common answer (control) | 2.0% |
| Qwen3.5-0.8B, as released | 0.5% |
| Qwen3.5-0.8B with 3 solved examples in the prompt | 2.0% |
| Qwen3.8-27B (34x larger) | 86.0% |
| Qwen3.8-27B with 3 solved examples | 82.0% |
| Qwen3.5-0.8B after its lesson | 43.0% |

- Double entry (two independently written graders): 99.4% → 100.0% agreement over 2 rounds.
- Exam controls: gold answers pass 100.0%, shuffled answers pass 0.0%.
- Taught on: RTX 3090 (France, FR, $0.107/h, interruptible), RTX 3090 (France, FR, $0.107/h, interruptible); moved machine 1 time(s) (owner eviction drill).
- Spent: hosted 27B reference exam and tokens $1.52, faculty server on Vast $0.32, lesson GPU time on Vast $0.09 (total $1.92; Vast bills each host's network traffic separately, see CLAIMS.md).
- Sign-offs asked: 3; tool calls refused: 0.
<!-- RESULTS:END -->

## What happens in a lesson

1. **Syllabus.** The Dean turns your one line into a precise spec: input format, output format, and a decision rule with its tie-breaks.
2. **Two people, one rule, no talking.** The Examiner writes the exam generator and grader. The Tutor, who can never see the exam, writes the training data generator and the reward. Both are checked in a sandbox: deterministic, varied, no single answer covering more than a fifth of items, and each grader must pass its own answers.
3. **Double entry.** Both graders mark the same few hundred (prompt, answer) pairs, built from both generators and from deliberately wrong answers. Below 98% agreement the syllabus is ambiguous; the Dean rewrites the rule and both sides resubmit. In practice the first round often lands around 80%, which is exactly the ambiguity that would have taught the student the wrong thing.
4. **Sealed exam.** The Examiner draws 200 items with a seed nobody sees, and the school runs controls on its own grader: the gold answers must pass, shuffled answers and "always the most common answer" must not.
5. **The bar.** Before any training, the untouched student, the student with three solved examples, a 27B model and the 27B with examples all sit the exam.
6. **Procurement.** The Bursar searches the live Vast market (Ampere or newer, CUDA 13, reliability ≥ 0.95), can rent two candidates for a few minutes to time a real training step on each, and proposes one interruptible machine with a bid and a cost estimate. **Nothing is rented until you approve it.**
7. **The lesson.** LoRA SFT, then GRPO with the Tutor's reward, on the rented GPU. Every few steps the adapter is checkpointed to the run's Hugging Face repo. If the machine is outbid, the Bursar rents another one and the lesson resumes from the same step.
8. **Freeze, then the exam.** The graduate's weights are hashed into the log *before* the exam is revealed to it. The exam is sat on the school's own machine, so the hidden items never touch a rented host.
9. **Receipt.** Every GPU second and every LLM token is charged to a ledger against a hard cap, and the run ends with a tuition receipt.

## Why the numbers can be trusted

| Claim | How it is enforced |
|---|---|
| The Tutor never saw the exam | Tutor code runs in a sandbox whose audit hook refuses reads of the exam directory; attempts are logged as `tool.denied` |
| The grader measures the rule, not one reading of it | Double entry between two independently written graders, ≥ 98% agreement |
| The exam is not trivially passable | Controls: gold answers pass 100%, shuffled answers and the most common answer score near zero |
| The graduate was frozen before the exam | `graduate.frozen` (sha256 of the adapter) precedes `exam.sat` in the log |
| The log was not edited afterwards | Every event carries the sha256 of the previous one; `hedgeschool verify` and the web viewer recompute the chain byte for byte |
| Money was spent only with consent | Rentals, high bids, on-demand machines, budget raises and publishing go through a sign-off queue enforced in code; no answer within 15 minutes is a no |
| Spend never exceeds the cap | A watchdog charges GPU time from Vast's own price per hour and destroys every instance of the run at the cap, when idle, or when stuck |

## Built on Vast.ai

- **Live market as an input.** Keyless offer search (`/api/v0/bundles`) feeds the Bursar, and a snapshot of several hundred real offers becomes reference material for skills about buying GPUs.
- **Interruptible instances by default.** Bids at or near the minimum, with eviction treated as a normal event rather than a failure.
- **The instance API end to end.** Create with a bid, poll state, read logs for metrics, stop, destroy; the worker destroys itself if the school ever goes silent.
- **Benchmark before you buy.** Two candidate machines are timed on the same training micro-run and compared in dollars per 1,000 steps.
- **What we learned about the bill.** Over the whole build (6.43 GPU-hours, failed runs included) Vast billed $2.19 for GPU time and $2.34 for network traffic and storage. Hosts price traffic very differently (we saw $0 to $53 per TB), and a 17.6 GB model download or a stream of checkpoint uploads can cost more than the GPU itself. The Bursar now reads each offer's transfer price, skips hosts above $10/TB, and lessons checkpoint every 50 steps.

## Run it

```bash
uv sync
export VENICE_API_KEY=...        # or any OpenAI-compatible endpoint for the faculty (see below)
export VAST_API_KEY=...          # your Vast.ai key
export HF_TOKEN=... HS_HF_NAMESPACE=<your-hf-username>
export HS_CAMPUS=vast HEDGESCHOOL_OWNER_TOKEN=$(openssl rand -hex 16)

uv run hedgeschool serve &                           # API + live event streams on :8765
uv run hedgeschool enroll "teach a model to resolve casual date phrases to YYYY-MM-DD"
uv run hedgeschool watch <run_id>                    # sign-off requests show up here
uv run hedgeschool approve <run_id> <approval_id>
uv run hedgeschool verify runs/<run_id>/log.jsonl
```

| Variable | Meaning |
|---|---|
| `HS_LLM_PROVIDER` | `venice` (hosted open weights) or `vast` (your own inference server on Vast) |
| `HS_LLM_MODEL` | faculty model, default `inkling-2-mini` |
| `HS_REFERENCE_MODEL` | the large model that sits the exam as the bar, default `qwen-3-8-27b` |
| `HS_CAMPUS` | `vast` to rent GPUs, `local` to train on this machine's GPU |
| `HS_CAMPUS_PYTHON` | Python with the `campus` extras, used for local training and for the exam hall |
| `HS_STUDENT` | default `Qwen/Qwen3.5-0.8B` |

An MCP server (`hedgeschool-mcp`) exposes enrol, runs, pending sign-offs, decide, verify and market to any coding agent. It only passes on a decision the human has made.

## Honest limits

- A skill must be checkable by a short deterministic function of the prompt text. Open-ended writing is out of scope.
- Double entry catches ambiguity between two readings of the syllabus. It cannot catch a syllabus that both teachers misread the same way.
- The exam sits on the school's machine; the graduate's adapter comes from the run's Hugging Face repo, whose history shows every checkpoint.

## What we reused

Open models: Qwen3.5-0.8B (student), Inkling 2 Mini (faculty), Qwen3.8-27B (reference). Libraries: Hugging Face transformers, TRL, PEFT, datasets, huggingface_hub, llama.cpp (GGUF export), wllama (in-browser inference), FastAPI, Next.js. Everything else in this repository was written for this project.

## License

MIT
