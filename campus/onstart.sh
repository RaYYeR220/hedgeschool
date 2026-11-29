#!/usr/bin/env bash
# Hedgeschool campus bootstrap for a rented GPU (stock image such as
# vllm/vllm-openai or pytorch/pytorch with torch 2.14, host driver >= 580, CUDA 13).
#
# Env: HS_BUNDLE_URL (required)   bundle.json to train
#      HS_CAMPUS_URL              tar.gz holding campus/ (skipped if already present)
#      HF_TOKEN, HS_METRICS_URL   passed through to train.py
#      HS_WORKDIR (/workspace/hs) HS_IDLE_EXIT_S (600)  HS_EXIT=stop|destroy|none (stop)
set -uo pipefail

W="${HS_WORKDIR:-/workspace/hs}"
mkdir -p "$W" && cd "$W" || exit 1
exec > >(tee -a "$W/campus.log") 2>&1
echo "HSMETRIC {\"phase\":\"boot\",\"host\":\"$(hostname)\"}"

export HF_HOME="${HF_HOME:-$W/hf}" PYTHONUNBUFFERED=1 PIP_ROOT_USER_ACTION=ignore

finish() {
  local rc=$1
  echo "HSMETRIC {\"phase\":\"exit\",\"rc\":$rc}"
  # Leave a window for the orchestrator to pull logs and the final adapter.
  sleep "${HS_IDLE_EXIT_S:-600}"
  local act="${HS_EXIT:-stop}"
  if [ "$act" != none ] && [ -n "${CONTAINER_ID:-}" ] && [ -n "${CONTAINER_API_KEY:-}" ]; then
    if [ "$act" = destroy ]; then
      curl -s -X DELETE -H "Authorization: Bearer $CONTAINER_API_KEY" \
        "https://console.vast.ai/api/v0/instances/$CONTAINER_ID/"
    else
      curl -s -X PUT -H "Authorization: Bearer $CONTAINER_API_KEY" \
        -H 'Content-Type: application/json' -d '{"state":"stopped"}' \
        "https://console.vast.ai/api/v0/instances/$CONTAINER_ID/"
    fi
  fi
  exit "$rc"
}

# The image's own Python (conda, with torch preinstalled) comes first; the host OS Python is a fallback.
PY=python3
for c in /opt/conda/bin/python /venv/main/bin/python; do [ -x "$c" ] && { PY=$c; break; }; done
command -v $PY >/dev/null || PY=python
export PIP_BREAK_SYSTEM_PACKAGES=1
echo "HSMETRIC {\"phase\":\"python\",\"path\":\"$PY\"}"

# 1. Campus code
if [ ! -f "$W/campus/train.py" ]; then
  if [ -z "${HS_CAMPUS_URL:-}" ]; then echo "no campus code"; finish 2; fi
  curl -fsSL --retry 5 "$HS_CAMPUS_URL" -o campus.tgz && tar -xzf campus.tgz -C "$W" || finish 2
  # Accept archives that wrap campus/ in a top-level folder.
  [ -f "$W/campus/train.py" ] || { d=$(dirname "$(find "$W" -path '*/campus/train.py' | head -1)"); ln -sfn "$d" "$W/campus"; }
fi

# 2. Dependencies. Keep a preinstalled torch/vllm if the image already matches.
$PY -m pip install -q --upgrade pip
$PY -m pip install -q -r "$W/campus/requirements.txt" || finish 3

# 2b. Benchmark-only machines: measure one fixed training micro-run and leave.
if [ "${HS_MODE:-train}" = bench ]; then
  R=$($PY "$W/campus/bench.py" --steps "${HS_BENCH_STEPS:-20}" | tail -1)
  echo "HSMETRIC {\"phase\":\"bench\",\"result\":${R:-null}}"
  HS_IDLE_EXIT_S=30 finish 0
fi

# 3. Bundle (and vLLM only when the bundle asks for it)
if [ -z "${HS_BUNDLE_URL:-}" ]; then echo "HS_BUNDLE_URL not set"; finish 2; fi
curl -fsSL --retry 5 "$HS_BUNDLE_URL" -o "$W/bundle.json" || finish 4
if grep -q '"use_vllm": *true' "$W/bundle.json"; then
  $PY -c 'import vllm' 2>/dev/null || $PY -m pip install -q 'vllm==0.34.0' || finish 3
fi
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || true

# 4. Train, resuming from local or Hub checkpoint. Retry once on a crash.
for attempt in 1 2; do
  $PY "$W/campus/train.py" --bundle "$W/bundle.json" --resume && finish 0
  echo "HSMETRIC {\"phase\":\"retry\",\"attempt\":$attempt}"
done
finish 1
