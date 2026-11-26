#!/usr/bin/env python
"""Merge a LoRA adapter into its base model and save a standard Hugging Face folder.

    python merge.py --base Qwen/Qwen3.5-0.8B --adapter runs/x/final --out merged/

The output has the same architecture and weight names as the base checkpoint, so the
usual export tools (ONNX, GGUF converters, vLLM) treat it like the original model.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_student, load_tokenizer, quiet_progress_bars, render_prompt, resolve_adapter  # noqa: E402

# Non-weight files worth carrying over from the base repo (processors, templates).
EXTRA_FILES = ("chat_template.jinja", "preprocessor_config.json", "video_preprocessor_config.json",
               "generation_config.json", "LICENSE")


def _copy_extras(base: str, out: Path) -> None:
    for name in EXTRA_FILES:
        if (out / name).exists():
            continue
        src = Path(base) / name
        if not src.exists():
            try:
                from huggingface_hub import hf_hub_download

                src = Path(hf_hub_download(base, name))
            except Exception:
                continue
        shutil.copy(src, out / name)


def merge(base: str, adapter: str, out: str, device: str = "cpu", check: bool = True) -> dict:
    import torch
    from peft import PeftModel

    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    adapter_dir = resolve_adapter(adapter)
    model = load_student(base, dtype=torch.bfloat16, device_map=device)
    model = PeftModel.from_pretrained(model, str(adapter_dir)).merge_and_unload()
    tok = load_tokenizer(base)
    # Make the end-of-turn token a stop token for every runtime that reads generation_config.
    eos = model.generation_config.eos_token_id
    eos = [eos] if isinstance(eos, int) else list(eos or [])
    if tok.eos_token_id not in eos:
        model.generation_config.eos_token_id = [tok.eos_token_id, *eos]
    model.save_pretrained(str(out_dir))
    tok.save_pretrained(str(out_dir))
    _copy_extras(base, out_dir)
    n_params = sum(p.numel() for p in model.parameters())
    del model
    info = {"out": str(out_dir), "base": base, "adapter": str(adapter_dir), "params": n_params}

    if check:
        # Reload the merged folder from disk and answer one prompt greedily.
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        m = load_student(str(out_dir), device_map=dev).eval()
        t = load_tokenizer(str(out_dir))
        enc = t(render_prompt(t, "Reply with the single word: ready"), return_tensors="pt",
                add_special_tokens=False).to(dev)
        with torch.inference_mode():
            seq = m.generate(**enc, max_new_tokens=8, do_sample=False)
        info["check"] = t.decode(seq[0, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        info["class"] = type(m).__name__
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--adapter", required=True, help="adapter dir or Hub repo (repo or repo:subdir)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cpu", help="where to merge (cpu keeps the GPU free)")
    ap.add_argument("--no_check", action="store_true", help="skip the reload + generate check")
    args = ap.parse_args()
    quiet_progress_bars()
    print(json.dumps(merge(args.base, args.adapter, args.out, args.device, not args.no_check)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
