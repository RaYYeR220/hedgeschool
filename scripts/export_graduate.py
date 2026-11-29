#!/usr/bin/env python
"""Turn a merged (LoRA-merged or fully fine-tuned) Qwen3.5-0.8B HF folder into browser artifacts.

Targets
  gguf : llama.cpp convert_hf_to_gguf.py -> BF16 GGUF -> llama-quantize (Q4_K_M by default) -> for wllama
  onnx : "weight transplant" into the onnx-community/Qwen3.5-0.8B-Text-ONNX graph -> for transformers.js
         The published graph (com.microsoft LinearAttention / CausalConvWithState / GroupQueryAttention /
         MatMulNBits / GatherBlockQuantized ops) is reused as-is; only its weights are replaced with ours,
         re-quantized with the same 4-bit block scheme (block 32, asymmetric uint4, see quantize_4bit).
         On the base model it reproduces the published q4f16 + q4 files byte-for-byte (682/694 tensors;
         the other 12 are 1-ulp float32 differences in -exp(A_log)). Check with --verify.

usage
  python export_graduate.py MERGED_DIR OUT_DIR [--target gguf|onnx|both] [--gguf-quant Q4_K_M|Q8_0]
                            [--dtypes q4f16,q4] [--verify] [--use-merged-chat-template]

  OUT_DIR/graduate-<quant>.gguf                       <- wllama: loadModelFromUrl('.../graduate-Q4_K_M.gguf')
  OUT_DIR/onnx-graduate/{config.json,tokenizer*,onnx/model_q4f16.onnx(+_data)}
                                                     <- transformers.js: env.localModelPath / HF repo upload

env: LLAMA_CPP_DIR (default ./llama.cpp next to this file; clone https://github.com/ggml-org/llama.cpp), LLAMA_QUANTIZE (default ./tools/llama-bin/llama-quantize[.exe])
deps: torch, safetensors, numpy, onnx, huggingface_hub (+ llama.cpp convert requirements for gguf)
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_REPO = "onnx-community/Qwen3.5-0.8B-Text-ONNX"
TEMPLATE_REV = "25cdf33f386b487a25f3d743e86442517bdb77ff"  # onnx-community commit verified on 2026-11-26
EXPECT = {"model_type": "qwen3_5", "hidden_size": 1024, "num_hidden_layers": 24, "vocab_size": 248320}


# ----------------------------------------------------------------------------- common
def text_config(cfg):
    return cfg.get("text_config", cfg)


def check_config(merged_dir):
    cfg = json.load(open(os.path.join(merged_dir, "config.json")))
    tc = text_config(cfg)
    mt = cfg.get("model_type", "")
    if not mt.startswith("qwen3_5"):
        sys.exit(f"model_type={mt!r}: this recipe is for Qwen3.5 (qwen3_5 / qwen3_5_text)")
    for k in ("hidden_size", "num_hidden_layers", "vocab_size"):
        if tc.get(k) != EXPECT[k]:
            sys.exit(f"{k}={tc.get(k)} but the 0.8B graph expects {EXPECT[k]} (added tokens / different size?)")
    return cfg


# ----------------------------------------------------------------------------- GGUF
def fix_tokenizer_class(merged_dir):
    """Newer transformers write tokenizer_class "Qwen3_5Tokenizer"; the GGUF converter expects the
    published Qwen2Tokenizer name (same vocabulary and merges)."""
    p = os.path.join(merged_dir, "tokenizer_config.json")
    if os.path.exists(p):
        cfg = json.load(open(p, encoding="utf-8"))
        if cfg.get("tokenizer_class") == "Qwen3_5Tokenizer":
            cfg["tokenizer_class"] = "Qwen2Tokenizer"
            json.dump(cfg, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def export_gguf(merged_dir, out_dir, quant):
    llama = os.environ.get("LLAMA_CPP_DIR", os.path.join(HERE, "llama.cpp"))
    exe = os.environ.get("LLAMA_QUANTIZE", os.path.join(HERE, "tools", "llama-bin",
                                                       "llama-quantize.exe" if os.name == "nt" else "llama-quantize"))
    conv = os.path.join(llama, "convert_hf_to_gguf.py")
    os.makedirs(out_dir, exist_ok=True)
    final = os.path.join(out_dir, f"graduate-{quant}.gguf")
    if quant.upper() in ("Q8_0", "BF16", "F16"):
        # the converter writes these directly, no llama-quantize needed
        subprocess.run([sys.executable, conv, merged_dir, "--outtype", quant.lower(), "--no-mtp",
                        "--outfile", final], check=True)
    else:
        bf16 = os.path.join(out_dir, "graduate-BF16.gguf")
        subprocess.run([sys.executable, conv, merged_dir, "--outtype", "bf16", "--no-mtp", "--outfile", bf16],
                       check=True)
        subprocess.run([exe, bf16, final, quant], check=True)
        os.remove(bf16)
    print(f"[gguf] {final}  {os.path.getsize(final) / 1e6:.1f} MB")
    return final


# ----------------------------------------------------------------------------- ONNX transplant
def load_hf_weights(merged_dir):
    """Canonical names: embed_tokens.weight, norm.weight, layers.N.<module>.<param>  (float32 numpy)."""
    import torch
    from safetensors import safe_open
    out = {}
    files = sorted(glob.glob(os.path.join(merged_dir, "*.safetensors")))
    if not files:
        sys.exit(f"no *.safetensors in {merged_dir} (save the merged model with safe_serialization=True)")
    for f in files:
        with safe_open(f, framework="pt") as sf:
            for k in sf.keys():
                if k.startswith(("mtp.", "model.visual.", "visual.")):
                    continue
                c = re.sub(r"^(model\.language_model\.|model\.|language_model\.model\.|language_model\.)", "", k)
                t = sf.get_tensor(k)
                if c.endswith("A_log"):
                    out[c] = (-torch.exp(t.to(torch.bfloat16).float())).numpy()   # stored as A_neg_exp
                    continue
                # the reference export ran the model in bf16 -> round every weight through bf16 to match it
                out[c] = t.to(torch.bfloat16).to(torch.float32).numpy()
    if "lm_head.weight" in out:
        if not np.array_equal(out["lm_head.weight"], out["embed_tokens.weight"]):
            sys.exit("lm_head differs from embed_tokens (untied). The graph shares one 4-bit table; retie or use GGUF.")
        del out["lm_head.weight"]
    return out


QUANT_RE = re.compile(r"^model_(?:layers_(\d+)_(gdn|attn|mlp)_(\w+?)_MatMul|(embed_tokens))_weight_(quant|scales|zp)$")
MODULE = {"gdn": "linear_attn", "attn": "self_attn", "mlp": "mlp"}


def hf_name_for_quant(m):
    layer, mod, proj, emb, _ = m.groups()
    return "embed_tokens.weight" if emb else f"layers.{layer}.{MODULE[mod]}.{proj}.weight"


def float_value(name, W):
    """Value of a non-quantized template initializer computed from HF weights (float32), or None to keep."""
    if name == "model.layers.24.final_norm_layernorm.weight":
        return 1.0 + W["norm.weight"]                        # Qwen3.5 RMSNorm is zero-centred: x * (1 + w)
    m = re.match(r"^model\.layers\.(\d+)\.(.+)$", name)
    if not m:
        return None                                           # cos/sin cache, constants: architecture-only
    i, rest = m.groups()
    p = f"layers.{i}."
    table = {
        "input_layernorm.weight": lambda: 1.0 + W[p + "input_layernorm.weight"],
        "post_attention_layernorm.weight": lambda: 1.0 + W[p + "post_attention_layernorm.weight"],
        "attn.q_norm.layernorm.weight": lambda: 1.0 + W[p + "self_attn.q_norm.weight"],
        "attn.k_norm.layernorm.weight": lambda: 1.0 + W[p + "self_attn.k_norm.weight"],
        "gdn.norm.weight": lambda: W[p + "linear_attn.norm.weight"],          # gated RMSNorm: plain weight
        "gdn.conv1d.weight_3d": lambda: W[p + "linear_attn.conv1d.weight"],
        "gdn.dt_bias": lambda: W[p + "linear_attn.dt_bias"],
        "gdn.A_neg_exp": lambda: W[p + "linear_attn.A_log"],                 # already -exp(A_log), see loader
    }
    if rest not in table:
        raise KeyError(f"unmapped initializer {name}")
    return table[rest]()


def quantize_4bit(w_nk, scale_dtype, bs=32, rows=16384):
    """HF weight [N, K] -> MatMulNBits / GatherBlockQuantized blobs: uint4 asymmetric, blocks of 32 along K.

    fp32 math: scale = (max(x,0) - min(x,0)) / 15, zp = round(-min/scale), q = round(x/scale + zp) (ties to
    even), clipped to [0, 15], two nibbles per byte (low first); scales stored as `scale_dtype`.
    This reproduces the published onnx-community q4f16 files bit-for-bit (checked with --verify).
    """
    n, k = w_nk.shape
    assert k % bs == 0 and (k // bs) % 2 == 0
    kb = k // bs
    packed = np.empty((n, kb, bs // 2), np.uint8)
    zpk = np.empty((n, kb // 2), np.uint8)
    scales = np.empty((n, kb), scale_dtype)
    for r0 in range(0, n, rows):                              # chunked: the embedding is 248320 x 1024
        x = w_nk[r0:r0 + rows].astype(np.float32).reshape(-1, kb, bs)
        mn = np.minimum(x.min(-1), 0)
        mx = np.maximum(x.max(-1), 0)
        s = ((mx - mn) / np.float32(15.0)).astype(np.float32)
        # a scale that underflows in fp16 (blocks of ~1e-37 values exist in layer 0) becomes 1.0, as in the reference
        s = np.where(s.astype(np.float16) == 0, np.float32(1), s)
        zp = np.clip(np.round(-mn / s), 0, 15)
        q = np.clip(np.round(x / s[..., None] + zp[..., None]), 0, 15).astype(np.uint8)
        packed[r0:r0 + rows] = q[..., 0::2] | (q[..., 1::2] << 4)
        zp = zp.astype(np.uint8)
        zpk[r0:r0 + rows] = zp[:, 0::2] | (zp[:, 1::2] << 4)
        scales[r0:r0 + rows] = s.astype(scale_dtype)
    return packed, scales, zpk


def export_onnx(merged_dir, out_dir, dtypes, verify, use_merged_template):
    import onnx
    from onnx import numpy_helper
    from huggingface_hub import snapshot_download

    pats = ["*.json", "*.jinja"] + [f"onnx/model_{d}.onnx*" for d in dtypes]
    tdir = snapshot_download(TEMPLATE_REPO, revision=TEMPLATE_REV, allow_patterns=pats)
    W = load_hf_weights(merged_dir)
    dst = os.path.join(out_dir, "onnx-graduate")
    os.makedirs(os.path.join(dst, "onnx"), exist_ok=True)

    work = os.path.join(out_dir, ".template")
    os.makedirs(work, exist_ok=True)
    for dtype in dtypes:
        # the HF cache stores symlinks and onnx refuses symlinked external data -> copy real files first
        for f in glob.glob(os.path.join(tdir, "onnx", f"model_{dtype}.onnx*")):
            shutil.copy(f, os.path.join(work, os.path.basename(f)))
        model = onnx.load(os.path.join(work, f"model_{dtype}.onnx"), load_external_data=True)
        inits = {t.name: t for t in model.graph.initializer}
        used, stats, qcache = set(), {"replaced": 0, "kept": 0, "exact": 0, "diff": []}, {}
        for name, t in inits.items():
            ref = numpy_helper.to_array(t)
            m = QUANT_RE.match(name)
            if m:
                hf = hf_name_for_quant(m)
                used.add(hf)
                if hf not in qcache:
                    sdt = np.float16 if inits[name.rsplit("_", 1)[0] + "_scales"].data_type == onnx.TensorProto.FLOAT16 \
                        else np.float32
                    qcache[hf] = dict(zip(("quant", "scales", "zp"), quantize_4bit(W[hf], sdt)))
                new = qcache[hf][m.group(5)].reshape(ref.shape)
            else:
                new = float_value(name, W)
                if new is None:
                    stats["kept"] += 1
                    continue
                new = new.reshape(ref.shape).astype(ref.dtype)
            if verify:
                if np.array_equal(new, ref):
                    stats["exact"] += 1
                else:
                    d = float(np.abs(new.astype(np.float64) - ref.astype(np.float64)).max())
                    frac = float((new != ref).mean())
                    stats["diff"].append((name, round(d, 6), round(frac, 6)))
            t.CopyFrom(numpy_helper.from_array(np.ascontiguousarray(new), name))
            stats["replaced"] += 1

        # every HF tensor must have landed somewhere (catches renamed / extra trained params such as biases).
        # Linear weights are tracked via `used`; the float table above raises KeyError for its own inputs.
        all_used = used | {k for k in W if re.search(r"(norm\.weight|conv1d\.weight|dt_bias|A_log)$", k)}
        missing = sorted(set(W) - all_used)
        if missing:
            sys.exit(f"HF tensors not mapped into the graph: {missing[:10]}")

        out = os.path.join(dst, "onnx", f"model_{dtype}.onnx")
        for f in glob.glob(out + "*"):
            os.remove(f)
        onnx.save_model(model, out, save_as_external_data=True, all_tensors_to_one_file=True,
                        location=f"model_{dtype}.onnx_data", size_threshold=1024)
        sz = sum(os.path.getsize(f) for f in glob.glob(out + "*")) / 1e6
        print(f"[onnx] {out}(+_data) {sz:.1f} MB  replaced={stats['replaced']} kept={stats['kept']}")
        if verify:
            print(f"[verify {dtype}] byte-identical to {TEMPLATE_REPO}: {stats['exact']}/{stats['replaced']}")
            for d in stats["diff"][:15]:
                print("   differs:", d)

    shutil.rmtree(work, ignore_errors=True)
    for f in os.listdir(tdir):
        if f.endswith((".json", ".jinja")):
            shutil.copy(os.path.join(tdir, f), dst)
    if use_merged_template and os.path.exists(os.path.join(merged_dir, "chat_template.jinja")):
        shutil.copy(os.path.join(merged_dir, "chat_template.jinja"), dst)
    gen = os.path.join(merged_dir, "generation_config.json")
    if os.path.exists(gen):
        g = json.load(open(gen))
        tg = json.load(open(os.path.join(dst, "generation_config.json")))
        tg.update({k: v for k, v in g.items() if k in ("temperature", "top_p", "top_k", "do_sample", "repetition_penalty")})
        json.dump(tg, open(os.path.join(dst, "generation_config.json"), "w"), indent=2)
    print(f"[onnx] transformers.js folder: {dst}")
    return dst


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("merged_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--target", choices=["gguf", "onnx", "both"], default="both")
    ap.add_argument("--gguf-quant", default="Q4_K_M")
    ap.add_argument("--dtypes", default="q4f16", help="comma list of onnx dtypes: q4f16 (WebGPU w/ shader-f16), q4")
    ap.add_argument("--verify", action="store_true", help="report byte-equality vs the onnx-community template")
    ap.add_argument("--use-merged-chat-template", action="store_true")
    a = ap.parse_args()
    check_config(a.merged_dir)
    fix_tokenizer_class(a.merged_dir)
    if a.target in ("gguf", "both"):
        export_gguf(a.merged_dir, a.out_dir, a.gguf_quant)
    if a.target in ("onnx", "both"):
        export_onnx(a.merged_dir, a.out_dir, a.dtypes.split(","), a.verify, a.use_merged_chat_template)


if __name__ == "__main__":
    main()
