#!/usr/bin/env python
"""Greedy evaluation of a student, with or without a LoRA adapter.

    python evaluate.py --model Qwen/Qwen3.5-0.8B [--adapter DIR|HF_REPO[:subdir]] \
        --items items.jsonl --out preds.jsonl [--max_new_tokens 128]

items.jsonl rows: {"id": ..., "prompt": "..."} (other fields are ignored).
preds.jsonl rows: {"id": ..., "completion": "..."}

Prompts go through the student's chat template with thinking off, exactly as in training.
Uses vLLM when it is importable (the adapter is merged into a temporary copy first), else
batched Hugging Face generate.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    chunks, load_jsonl, load_student, load_tokenizer, quiet_progress_bars, render_prompt, resolve_adapter,
)


def generate_hf(model_id: str, adapter: Path | None, texts: list[str], max_new: int, batch_size: int) -> list[str]:
    import torch
    from transformers import GenerationConfig

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tok = load_tokenizer(model_id)
    tok.padding_side = "left"
    model = load_student(model_id, device_map=device)
    if adapter is not None:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, str(adapter)).merge_and_unload()
    model.eval()

    eos = model.generation_config.eos_token_id
    eos = [eos] if isinstance(eos, int) else list(eos or [])
    if tok.eos_token_id not in eos:
        eos.append(tok.eos_token_id)
    gen = GenerationConfig(max_new_tokens=max_new, do_sample=False, eos_token_id=eos,
                           pad_token_id=tok.pad_token_id)

    # Longest prompts first keeps padding per batch small.
    order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
    results: dict[int, str] = {}
    for idx in chunks(order, batch_size):
        enc = tok([texts[i] for i in idx], return_tensors="pt", padding=True,
                  add_special_tokens=False).to(device)
        with torch.inference_mode():
            seqs = model.generate(**enc, generation_config=gen)
        new = seqs[:, enc["input_ids"].shape[1]:]
        for i, s in zip(idx, tok.batch_decode(new, skip_special_tokens=True)):
            results[i] = s
    return [results[i] for i in range(len(texts))]


def generate_vllm(model_id: str, adapter: Path | None, texts: list[str], max_new: int,
                  max_prompt_tokens: int) -> list[str]:
    from transformers import AutoConfig
    from vllm import LLM, SamplingParams

    path, tmp = model_id, None
    if adapter is not None:
        # Merging keeps this independent of vLLM's per-architecture LoRA support.
        from merge import merge

        tmp = tempfile.TemporaryDirectory(prefix="hs-merged-")
        merge(model_id, str(adapter), tmp.name, device="cuda", check=False)
        path = tmp.name
    kw = {}
    if getattr(AutoConfig.from_pretrained(path), "vision_config", None) is not None:
        kw["limit_mm_per_prompt"] = {"image": 0, "video": 0}  # text only: skip vision profiling
    llm = LLM(model=path, tokenizer=path, seed=0, gpu_memory_utilization=0.85,
              max_model_len=max_prompt_tokens + max_new + 16, **kw)
    outs = llm.generate(texts, SamplingParams(temperature=0.0, max_tokens=max_new))
    result = [o.outputs[0].text for o in outs]
    del llm
    if tmp is not None:
        tmp.cleanup()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, help="base model id or path")
    ap.add_argument("--adapter", default=None, help="LoRA adapter dir or Hub repo (repo or repo:subdir)")
    ap.add_argument("--items", required=True, help="JSONL with id + prompt (path or URL)")
    ap.add_argument("--out", required=True, help="output JSONL of {id, completion}")
    ap.add_argument("--max_new_tokens", type=int, default=128)
    ap.add_argument("--batch_size", type=int, default=16, help="HF generate batch size")
    ap.add_argument("--engine", choices=["auto", "vllm", "hf"], default="auto")
    args = ap.parse_args()
    quiet_progress_bars()

    items = load_jsonl(args.items)
    tok = load_tokenizer(args.model)
    texts = [render_prompt(tok, str(it["prompt"])) for it in items]
    adapter = resolve_adapter(args.adapter) if args.adapter else None

    engine = args.engine
    if engine == "auto":
        engine = "vllm" if importlib.util.find_spec("vllm") is not None else "hf"

    t0 = time.time()
    if engine == "vllm":
        max_prompt = max(len(tok(t, add_special_tokens=False)["input_ids"]) for t in texts)
        completions = generate_vllm(args.model, adapter, texts, args.max_new_tokens, max_prompt)
    else:
        completions = generate_hf(args.model, adapter, texts, args.max_new_tokens, args.batch_size)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for i, (it, c) in enumerate(zip(items, completions)):
            f.write(json.dumps({"id": it.get("id", i), "completion": c}, ensure_ascii=False) + "\n")
    print(json.dumps({"items": len(items), "engine": engine, "adapter": str(adapter) if adapter else None,
                      "seconds": round(time.time() - t0, 1), "out": str(out)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
