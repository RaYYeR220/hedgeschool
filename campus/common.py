"""Shared helpers for the campus worker: data loading, chat rendering, model loading, metrics."""
from __future__ import annotations

import json
import os
import queue
import threading
import urllib.request
from pathlib import Path
from typing import Any, Iterable

# Thinking is always off. Qwen3.5's template renders an empty think block
# ("<think>\n\n</think>\n\n") after the assistant header when enable_thinking is False,
# which is exactly what an assistant turn with no reasoning looks like at train time.
CHAT_KWARGS = {"enable_thinking": False}


# --------------------------------------------------------------------------- data

def read_text(src: str, base_dir: Path | None = None) -> str:
    """Read a local path (relative to base_dir) or an http(s) URL."""
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "hedgeschool-campus"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read().decode("utf-8")
    p = Path(src)
    if not p.is_absolute() and base_dir is not None:
        p = base_dir / p
    return p.read_text(encoding="utf-8")


def load_jsonl(src: str, base_dir: Path | None = None) -> list[dict]:
    rows = []
    for i, line in enumerate(read_text(src, base_dir).splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError(f"{src}: bad JSON on line {i + 1}: {e}") from e
    return rows


# --------------------------------------------------------------------------- chat

def render_prompt(tokenizer, prompt: str) -> str:
    """Single-turn user prompt -> chat-formatted text ending at the assistant answer slot."""
    return tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=False,
        add_generation_prompt=True,
        **CHAT_KWARGS,
    )


# --------------------------------------------------------------------------- model

def quiet_progress_bars() -> None:
    """Worker logs are parsed line by line; progress bars only add noise."""
    try:
        import datasets
        import huggingface_hub.utils
        import transformers

        datasets.disable_progress_bars()
        huggingface_hub.utils.disable_progress_bars()
        transformers.utils.logging.disable_progress_bar()
    except Exception:
        pass


def load_tokenizer(model_id: str):
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_id)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    return tok


def load_student(model_id: str, dtype=None, device_map=None):
    """Load the student as a causal LM.

    Multimodal checkpoints (e.g. Qwen3.5, whose config carries a vision tower) are loaded
    with their full image-text-to-text class so parameter names match the checkpoint on disk.
    That keeps LoRA adapters, merged exports and vLLM weight sync on one naming scheme.
    The vision tower stays frozen and unused; LoRA never targets it (see LORA_EXCLUDE).
    """
    import torch
    from transformers import AutoConfig, AutoModelForCausalLM, AutoModelForImageTextToText

    dtype = dtype or (torch.bfloat16 if torch.cuda.is_available() else torch.float32)
    cfg = AutoConfig.from_pretrained(model_id)
    kwargs: dict[str, Any] = {"dtype": dtype}
    if device_map is not None:
        kwargs["device_map"] = device_map
    if getattr(cfg, "vision_config", None) is not None:
        model = AutoModelForImageTextToText.from_pretrained(model_id, **kwargs)
    else:
        model = AutoModelForCausalLM.from_pretrained(model_id, **kwargs)
    return model


# LoRA goes on every Linear of the language model, never on the vision tower.
LORA_EXCLUDE = r".*(visual|vision_tower|vision_model|multi_modal_projector|mtp).*"


def lora_config(r: int, alpha: int, dropout: float = 0.0):
    from peft import LoraConfig

    return LoraConfig(
        r=r,
        lora_alpha=alpha,
        lora_dropout=dropout,
        target_modules="all-linear",
        exclude_modules=LORA_EXCLUDE,
        task_type="CAUSAL_LM",
    )


def resolve_adapter(adapter: str, cache_dir: Path | None = None) -> Path:
    """Local adapter dir, or a Hub repo id (optionally 'repo:subfolder')."""
    p = Path(adapter)
    if p.exists():
        return _find_adapter_dir(p)
    from huggingface_hub import snapshot_download

    repo, _, sub = adapter.partition(":")
    local = Path(snapshot_download(repo_id=repo, token=os.environ.get("HF_TOKEN") or None,
                                   cache_dir=str(cache_dir) if cache_dir else None))
    return _find_adapter_dir(local / sub if sub else local)


def _find_adapter_dir(p: Path) -> Path:
    for cand in (p, p / "final", p / "ckpt-latest"):
        if (cand / "adapter_config.json").exists():
            return cand
    raise FileNotFoundError(f"no adapter_config.json under {p}")


# --------------------------------------------------------------------------- metrics

class Metrics:
    """Prints `HSMETRIC {json}` lines and, if HS_METRICS_URL is set, POSTs each one.

    Posting runs on one daemon thread so ordering is kept and training never waits on
    the network; failures are swallowed.
    """

    def __init__(self) -> None:
        self.url = os.environ.get("HS_METRICS_URL") or None
        self.token = os.environ.get("HS_METRICS_TOKEN") or None
        self._q: queue.Queue[str | None] = queue.Queue(maxsize=10_000)
        self._t: threading.Thread | None = None
        if self.url:
            self._t = threading.Thread(target=self._pump, name="hs-metrics", daemon=True)
            self._t.start()

    def emit(self, rec: dict) -> None:
        line = json.dumps(rec, default=_jsonable, separators=(",", ":"))
        print("HSMETRIC " + line, flush=True)
        if self._t is not None:
            try:
                self._q.put_nowait(line)
            except queue.Full:
                pass

    def close(self, timeout: float = 10.0) -> None:
        if self._t is not None:
            self._q.put(None)
            self._t.join(timeout)

    def _pump(self) -> None:
        while True:
            line = self._q.get()
            if line is None:
                return
            try:
                headers = {"Content-Type": "application/json", "User-Agent": "hedgeschool-campus"}
                if self.token:
                    headers["Authorization"] = f"Bearer {self.token}"
                req = urllib.request.Request(self.url, data=line.encode(), headers=headers, method="POST")
                urllib.request.urlopen(req, timeout=5).close()
            except Exception:
                pass


def _jsonable(o: Any):
    try:
        return float(o)
    except Exception:
        return str(o)


def chunks(seq: list, n: int) -> Iterable[list]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
