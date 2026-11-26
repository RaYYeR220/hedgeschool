#!/usr/bin/env python
"""Hedgeschool campus trainer.

    python train.py --bundle bundle.json [--resume]

Teaches the student a narrow skill in two phases on one LoRA adapter:
  1. SFT on {prompt, completion} rows
  2. GRPO on {prompt, meta} rows, scored by the bundle's reward(prompt, completion, meta)

Every `ckpt_every` optimizer steps the adapter, optimizer state and a progress.json
({phase, step}) land in out_dir/ckpt-latest/ (and on the Hub when hf_repo + HF_TOKEN are
set), so `--resume` on a fresh machine continues from the same phase and step.

Metrics go to stdout as `HSMETRIC {json}` lines and, if HS_METRICS_URL is set, are POSTed.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    Metrics,
    load_jsonl,
    load_student,
    load_tokenizer,
    lora_config,
    quiet_progress_bars,
    read_text,
    render_prompt,
)

DEFAULT_BUNDLE = {
    "student": "Qwen/Qwen3.5-0.8B",
    "sft": {"rows": None, "steps": 0, "lr": 2e-4, "batch": 8},
    "grpo": {"prompts": None, "reward_code": None, "steps": 0, "num_generations": 4,
             "lr": 5e-6, "max_completion_tokens": 128},
    "lora": {"r": 16, "alpha": 32},
    "out_dir": "out",
    "hf_repo": None,
    "ckpt_every": 10,
    "use_vllm": False,
    "seed": 42,
}

PHASES = ("sft", "grpo", "done")


# --------------------------------------------------------------------------- bundle

def load_bundle(src: str) -> tuple[dict, Path]:
    if src.startswith(("http://", "https://")):
        raw, base_dir = read_text(src), Path.cwd()
    else:
        p = Path(src).resolve()
        raw, base_dir = p.read_text(encoding="utf-8"), p.parent
    user = json.loads(raw)
    b = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_BUNDLE.items()}
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(b.get(k), dict):
            b[k].update(v)
        else:
            b[k] = v
    out = Path(b["out_dir"])
    b["out_dir"] = str(out if out.is_absolute() else (base_dir / out))
    return b, base_dir


# --------------------------------------------------------------------------- checkpoints

class HubUploader:
    """Uploads ckpt snapshots to a Hub repo on a background thread; newest snapshot wins."""

    def __init__(self, repo: str, token: str, metrics: Metrics):
        from huggingface_hub import HfApi

        self.api, self.repo, self.metrics = HfApi(token=token), repo, metrics
        self.api.create_repo(repo, private=True, exist_ok=True)
        self._cv = threading.Condition()
        self._pending: tuple[Path, str, str] | None = None
        self._busy = False
        threading.Thread(target=self._run, name="hs-upload", daemon=True).start()

    def submit(self, folder: Path, path_in_repo: str, message: str) -> None:
        with self._cv:
            if self._pending is not None:  # superseded before it started
                shutil.rmtree(self._pending[0], ignore_errors=True)
            self._pending = (folder, path_in_repo, message)
            self._cv.notify()

    def flush(self, timeout: float = 900) -> None:
        end = time.time() + timeout
        with self._cv:
            while (self._pending is not None or self._busy) and time.time() < end:
                self._cv.wait(timeout=5)

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._pending is None:
                    self._cv.wait()
                folder, path_in_repo, message = self._pending
                self._pending, self._busy = None, True
            try:
                self.api.upload_folder(repo_id=self.repo, folder_path=str(folder),
                                       path_in_repo=path_in_repo, commit_message=message,
                                       delete_patterns="*")
                self.metrics.emit({"phase": "upload", "path": path_in_repo, "msg": message})
            except Exception as e:  # never kill training over an upload
                self.metrics.emit({"phase": "upload", "error": f"{type(e).__name__}: {e}"[:300]})
            finally:
                shutil.rmtree(folder, ignore_errors=True)
                with self._cv:
                    self._busy = False
                    self._cv.notify_all()


class Checkpoints:
    def __init__(self, out_dir: Path, hf_repo: str | None, metrics: Metrics):
        self.out_dir = out_dir
        self.latest = out_dir / "ckpt-latest"
        self.metrics = metrics
        token = os.environ.get("HF_TOKEN")
        self.uploader = HubUploader(hf_repo, token, metrics) if (hf_repo and token) else None
        self.hf_repo = hf_repo
        self._n = 0

    def progress(self) -> dict | None:
        f = self.latest / "progress.json"
        return json.loads(f.read_text()) if f.exists() else None

    def publish(self, phase: str, step: int, *, trainer_dir: Path | None = None, model=None) -> None:
        """Atomically replace ckpt-latest with a Trainer checkpoint dir or a bare adapter."""
        staging = self.out_dir / ".ckpt-staging"
        shutil.rmtree(staging, ignore_errors=True)
        if trainer_dir is not None:
            shutil.copytree(trainer_dir, staging)
        else:
            model.save_pretrained(str(staging))
        (staging / "progress.json").write_text(json.dumps(
            {"phase": phase, "step": step, "time": int(time.time())}))
        old = self.out_dir / ".ckpt-old"
        shutil.rmtree(old, ignore_errors=True)
        if self.latest.exists():
            self.latest.rename(old)
        staging.rename(self.latest)
        shutil.rmtree(old, ignore_errors=True)
        self.metrics.emit({"phase": phase, "step": step, "event": "checkpoint"})
        if self.uploader is not None:
            self._n += 1
            snap = self.out_dir / f".upload-{self._n}"
            shutil.copytree(self.latest, snap)
            self.uploader.submit(snap, "ckpt-latest", f"{phase} step {step}")

    def publish_final(self, model) -> Path:
        final = self.out_dir / "final"
        shutil.rmtree(final, ignore_errors=True)
        model.save_pretrained(str(final))
        if self.uploader is not None:
            snap = self.out_dir / ".upload-final"
            shutil.rmtree(snap, ignore_errors=True)
            shutil.copytree(final, snap)
            self.uploader.flush()  # let the last ckpt land before the final one
            self.uploader.submit(snap, "final", "final adapter")
            self.uploader.flush()
        return final

    def pull_from_hub(self) -> bool:
        """Fetch ckpt-latest from the Hub repo into out_dir. Returns True if found."""
        if not self.hf_repo:
            return False
        from huggingface_hub import snapshot_download

        tmp = self.out_dir / ".hub-pull"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            snapshot_download(repo_id=self.hf_repo, allow_patterns=["ckpt-latest/*"],
                              local_dir=str(tmp), token=os.environ.get("HF_TOKEN") or None)
        except Exception as e:
            self.metrics.emit({"phase": "resume", "error": f"hub pull failed: {e}"[:300]})
            return False
        src = tmp / "ckpt-latest"
        if not (src / "progress.json").exists():
            return False
        shutil.rmtree(self.latest, ignore_errors=True)
        shutil.move(str(src), str(self.latest))
        shutil.rmtree(tmp, ignore_errors=True)
        return True


# --------------------------------------------------------------------------- trainer hooks

def make_callback(phase: str, metrics: Metrics, ckpts: Checkpoints):
    import torch
    from transformers import TrainerCallback

    # Renames for the fields consumers care about; everything else numeric passes through.
    rename = {"reward": "reward_mean", "learning_rate": "lr", "completions/mean_length": "completion_len",
              "mean_token_accuracy": "token_acc"}
    skip = {"epoch", "total_flos"}

    class CampusCallback(TrainerCallback):
        def __init__(self):
            self.t0 = None
            self.step_s = None

        def on_step_begin(self, args, state, control, **kw):
            self.t0 = time.perf_counter()

        def on_step_end(self, args, state, control, **kw):
            if self.t0 is not None:
                self.step_s = time.perf_counter() - self.t0

        def on_log(self, args, state, control, logs=None, **kw):
            if not state.is_world_process_zero or not logs:
                return
            rec: dict = {"phase": phase, "step": state.global_step}
            if "train_runtime" in logs:
                rec["event"] = "summary"
            for k, v in logs.items():
                if k in skip or not isinstance(v, (int, float)) or isinstance(v, bool):
                    continue
                rec[rename.get(k, k.replace("/", "_"))] = round(float(v), 6)
            if self.step_s is not None and "event" not in rec:
                rec["step_s"] = round(self.step_s, 3)
            if torch.cuda.is_available():
                rec["peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 3)
            metrics.emit(rec)

        def on_save(self, args, state, control, **kw):
            if not state.is_world_process_zero:
                return
            src = Path(args.output_dir) / f"checkpoint-{state.global_step}"
            if src.exists():
                ckpts.publish(phase, state.global_step, trainer_dir=src)

    return CampusCallback()


def _drop_printer(trainer) -> None:
    # With tqdm off the Trainer prints raw log dicts; HSMETRIC lines already carry them.
    from transformers.trainer_callback import PrinterCallback

    trainer.remove_callback(PrinterCallback)


def common_args(b: dict, out: Path, steps: int, lr: float) -> dict:
    import torch

    ckpt_every = int(b.get("ckpt_every") or 0)
    bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    return dict(
        output_dir=str(out),
        max_steps=steps,
        learning_rate=lr,
        logging_steps=1,
        save_strategy="steps" if ckpt_every > 0 else "no",
        save_steps=max(ckpt_every, 1),
        save_total_limit=1,
        bf16=bf16,
        fp16=torch.cuda.is_available() and not bf16,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        report_to="none",
        seed=int(b.get("seed", 42)),
        dataloader_num_workers=0,
        disable_tqdm=True,
    )


# --------------------------------------------------------------------------- phases

def run_sft(b, base_dir, model, tok, out_dir, ckpts, metrics, resume_from):
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer

    s = b["sft"]
    rows = load_jsonl(s["rows"], base_dir)
    eos = tok.eos_token
    data = []
    for r in rows:
        completion = str(r["completion"])
        # Each answer ends with the end-of-turn token so the model learns to stop.
        if not completion.endswith(eos):
            completion += eos
        data.append({"prompt": render_prompt(tok, str(r["prompt"])), "completion": completion})
    ds = Dataset.from_list(data)

    batch = int(s["batch"])
    micro = int(s.get("micro_batch") or batch)
    accum = max(1, math.ceil(batch / micro))
    cfg = SFTConfig(
        **common_args(b, out_dir / "_trainer" / "sft", int(s["steps"]), float(s["lr"])),
        per_device_train_batch_size=micro,
        gradient_accumulation_steps=accum,
        max_length=int(s.get("max_len", 1024)),
        packing=False,
        completion_only_loss=True,
    )
    metrics.emit({"phase": "sft", "step": 0, "event": "start", "rows": len(ds), "micro_batch": micro,
                  "grad_accum": accum, "resume_from": str(resume_from) if resume_from else None})
    trainer = SFTTrainer(model=model, args=cfg, train_dataset=ds, processing_class=tok,
                         callbacks=[make_callback("sft", metrics, ckpts)])
    _drop_printer(trainer)
    trainer.train(resume_from_checkpoint=str(resume_from) if resume_from else None)
    return trainer.model


def compile_reward(code: str):
    ns: dict = {"__name__": "hs_reward"}
    exec(compile(code, "<reward_code>", "exec"), ns)
    fn = ns.get("reward")
    if not callable(fn):
        raise ValueError("reward_code must define reward(prompt, completion, meta) -> float")
    return fn


def run_grpo(b, base_dir, model, tok, out_dir, ckpts, metrics, resume_from):
    from datasets import Dataset
    from trl import GRPOConfig, GRPOTrainer

    g = b["grpo"]
    user_reward = compile_reward(g["reward_code"])
    errors = {"n": 0}

    def reward(completions, user_prompt, meta_json, **_):
        out = []
        for c, p, m in zip(completions, user_prompt, meta_json):
            text = c if isinstance(c, str) else c[-1]["content"]
            try:
                v = float(user_reward(p, text, json.loads(m)))
                if not math.isfinite(v):
                    v = 0.0
            except Exception:
                if errors["n"] < 3:
                    traceback.print_exc()
                errors["n"] += 1
                v = 0.0
            out.append(v)
        return out

    rows = load_jsonl(g["prompts"], base_dir)
    # The prompt is pre-rendered with the chat template (thinking off), so TRL treats it
    # as plain text. The raw prompt and meta ride along as extra columns for the reward;
    # meta is JSON-encoded so rows with different meta shapes share one Arrow schema.
    ds = Dataset.from_list([{
        "prompt": render_prompt(tok, str(r["prompt"])),
        "user_prompt": str(r["prompt"]),
        "meta_json": json.dumps(r.get("meta") or {}),
    } for r in rows])

    G = int(g["num_generations"])
    prompts_per_step = int(g.get("prompts_per_step", 4))
    max_completion = int(g["max_completion_tokens"])
    kw = dict(
        **common_args(b, out_dir / "_trainer" / "grpo", int(g["steps"]), float(g["lr"])),
        per_device_train_batch_size=G,          # one prompt group per micro-batch
        gradient_accumulation_steps=prompts_per_step,
        num_generations=G,
        max_completion_length=max_completion,
        temperature=float(g.get("temperature", 1.0)),
        beta=float(g.get("beta", 0.0)),
    )
    if b.get("use_vllm"):
        # vLLM runs inside this process and shares the GPU (TRL "colocate" mode; TRL sets the
        # torch.distributed env it needs). Before each generation round TRL merges the LoRA
        # into the base weights and pushes them to vLLM under the checkpoint's parameter
        # names, which is why load_student keeps the checkpoint's own model class.
        max_prompt = max(len(tok(p, add_special_tokens=False)["input_ids"]) for p in ds["prompt"])
        kw.update(
            use_vllm=True,
            vllm_mode="colocate",
            vllm_gpu_memory_utilization=float(g.get("vllm_gpu_memory_utilization", 0.3)),
            vllm_max_model_length=max_prompt + max_completion + 16,
            vllm_enable_sleep_mode=bool(g.get("vllm_sleep", False)),
        )
    cfg = GRPOConfig(**kw)
    metrics.emit({"phase": "grpo", "step": 0, "event": "start", "prompts": len(ds),
                  "num_generations": G, "prompts_per_step": prompts_per_step,
                  "use_vllm": bool(b.get("use_vllm")),
                  "resume_from": str(resume_from) if resume_from else None})
    trainer = GRPOTrainer(model=model, reward_funcs=[reward], args=cfg, train_dataset=ds,
                          processing_class=tok, callbacks=[make_callback("grpo", metrics, ckpts)])
    _drop_printer(trainer)
    trainer.train(resume_from_checkpoint=str(resume_from) if resume_from else None)
    if errors["n"]:
        metrics.emit({"phase": "grpo", "event": "reward_errors", "count": errors["n"]})
    return trainer.model


def load_adapter_weights(model, adapter_dir: Path) -> None:
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file

    res = set_peft_model_state_dict(model, load_file(str(adapter_dir / "adapter_model.safetensors")))
    bad = list(getattr(res, "unexpected_keys", []) or [])
    if bad:
        raise RuntimeError(f"adapter in {adapter_dir} does not match this model: {bad[:5]}")


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True, help="bundle.json path or URL")
    ap.add_argument("--resume", action="store_true", help="continue from ckpt-latest (local, else hf_repo)")
    args = ap.parse_args()

    t_start = time.time()
    quiet_progress_bars()
    b, base_dir = load_bundle(args.bundle)
    out_dir = Path(b["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics = Metrics()
    ckpts = Checkpoints(out_dir, b.get("hf_repo"), metrics)

    sft_steps = int(b["sft"].get("steps") or 0) if b["sft"].get("rows") else 0
    grpo_steps = int(b["grpo"].get("steps") or 0) if b["grpo"].get("prompts") else 0

    progress = None
    if args.resume:
        progress = ckpts.progress()
        if progress is None and ckpts.pull_from_hub():
            progress = ckpts.progress()
    else:
        # Fresh run: stale state from an earlier run must not be mistaken for ours.
        shutil.rmtree(ckpts.latest, ignore_errors=True)
        shutil.rmtree(out_dir / "_trainer", ignore_errors=True)
    phase, step = (progress["phase"], int(progress["step"])) if progress else ("sft", 0)
    if phase not in PHASES:
        raise ValueError(f"unknown phase in progress.json: {phase}")
    metrics.emit({"phase": "init", "student": b["student"], "resume": progress,
                  "sft_steps": sft_steps, "grpo_steps": grpo_steps, "use_vllm": bool(b.get("use_vllm"))})

    if phase == "done":
        final = out_dir / "final"
        if not (final / "adapter_config.json").exists() and (ckpts.latest / "adapter_config.json").exists():
            shutil.copytree(ckpts.latest, final, ignore=shutil.ignore_patterns("progress.json"))
        metrics.emit({"phase": "done", "resumed": True, "final_dir": str(final)})
        metrics.close()
        return 0

    import torch
    from peft import get_peft_model

    torch.manual_seed(int(b.get("seed", 42)))
    tok = load_tokenizer(b["student"])
    model = load_student(b["student"])
    model.config.use_cache = False
    model.config.get_text_config().use_cache = False
    model = get_peft_model(model, lora_config(int(b["lora"]["r"]), int(b["lora"]["alpha"])))
    trainable, total = model.get_nb_trainable_parameters()
    metrics.emit({"phase": "init", "trainable_params": trainable, "total_params": total,
                  "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"})

    def resumable(ph: str) -> Path | None:
        # A Trainer checkpoint (trainer_state.json present) mid-phase resumes to the exact step.
        if phase == ph and step > 0 and (ckpts.latest / "trainer_state.json").exists():
            return ckpts.latest
        return None

    run_sft_now = phase == "sft" and step < sft_steps
    trainer_resumes_grpo = phase == "grpo" and step < grpo_steps and resumable("grpo") is not None
    if progress and not run_sft_now and not trainer_resumes_grpo \
            and (ckpts.latest / "adapter_model.safetensors").exists():
        # Earlier work (finished SFT, or a GRPO run that hit its last step) lives only in the
        # checkpoint's adapter: load it before continuing.
        load_adapter_weights(model, ckpts.latest)

    # Phase 1: SFT
    if run_sft_now:
        model = run_sft(b, base_dir, model, tok, out_dir, ckpts, metrics, resumable("sft"))
    if phase == "sft":
        ckpts.publish("grpo", 0, model=model)
        phase, step = "grpo", 0

    # Phase 2: GRPO
    if grpo_steps > 0 and step < grpo_steps:
        if not b["grpo"].get("reward_code"):
            raise ValueError("grpo.reward_code is required when grpo.steps > 0")
        model = run_grpo(b, base_dir, model, tok, out_dir, ckpts, metrics, resumable("grpo"))

    final = ckpts.publish_final(model)
    if ckpts.uploader is not None:
        ckpts.uploader.flush()  # the final adapter must land before a newer snapshot can replace it
    ckpts.publish("done", grpo_steps, model=model)
    if ckpts.uploader is not None:
        ckpts.uploader.flush()
    peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0.0
    metrics.emit({"phase": "done", "final_dir": str(final), "sft_steps": sft_steps,
                  "grpo_steps": grpo_steps, "wall_s": round(time.time() - t_start, 1),
                  "peak_mem_gb": round(peak, 3)})
    metrics.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
