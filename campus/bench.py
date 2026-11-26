#!/usr/bin/env python
"""GPU benchmark: a fixed, synthetic LoRA SFT micro-run on the student.

    python bench.py [--student Qwen/Qwen3.5-0.8B] [--steps 20]

Prints one JSON line:
    {"gpu": ..., "step_s": ..., "tokens_per_s": ..., "peak_mem_gb": ...}

The workload (batch, sequence length, LoRA rank, gradient checkpointing, bf16 autocast)
is fixed so numbers are comparable across GPUs for performance-per-dollar ranking.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_student, lora_config, quiet_progress_bars  # noqa: E402

BATCH, SEQ, RANK, ALPHA, WARMUP = 8, 128, 16, 32, 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--student", default="Qwen/Qwen3.5-0.8B")
    ap.add_argument("--steps", type=int, default=20, help="timed steps (after %d warmup steps)" % WARMUP)
    args = ap.parse_args()
    quiet_progress_bars()

    import torch
    from peft import get_peft_model

    if not torch.cuda.is_available():
        print(json.dumps({"gpu": None, "error": "no CUDA device"}), flush=True)
        return 1
    dev = "cuda"
    bf16 = torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16

    model = load_student(args.student, dtype=dtype, device_map=dev)
    model.config.use_cache = False
    model.config.get_text_config().use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, lora_config(RANK, ALPHA))
    model.train()
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1e-4)
    scaler = torch.amp.GradScaler("cuda", enabled=not bf16)

    g = torch.Generator().manual_seed(0)
    vocab = model.get_input_embeddings().num_embeddings
    x = torch.randint(1000, min(vocab, 60000), (BATCH, SEQ), generator=g).to(dev)

    torch.cuda.reset_peak_memory_stats()
    times = []
    for i in range(WARMUP + args.steps):
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        with torch.autocast("cuda", dtype=dtype):
            loss = model(input_ids=x, labels=x).loss
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize()
        if i >= WARMUP:
            times.append(time.perf_counter() - t0)

    step_s = statistics.median(times)
    print(json.dumps({
        "gpu": torch.cuda.get_device_name(0),
        "step_s": round(step_s, 4),
        "tokens_per_s": round(BATCH * SEQ / step_s, 1),
        "peak_mem_gb": round(torch.cuda.max_memory_allocated() / 2**30, 3),
        "gpu_mem_gb": round(torch.cuda.get_device_properties(0).total_memory / 2**30, 1),
        "batch": BATCH, "seq": SEQ, "lora_r": RANK, "steps": args.steps,
        "dtype": str(dtype).removeprefix("torch."), "torch": torch.__version__,
        "student": args.student,
    }), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
