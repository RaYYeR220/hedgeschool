# Source this before `hedgeschool serve` to run lessons on Vast.
#   source scripts/school_env.sh            (reads keys from $HS_SECRETS, default ~/.claude/secrets.env)
_secret() { grep -E "^$1=" "${HS_SECRETS:-$HOME/.claude/secrets.env}" | tail -1 | cut -d= -f2- | tr -d '\r"'"'"; }
export VAST_API_KEY="$(_secret VAST_API_KEY)" HF_TOKEN="$(_secret HF_TOKEN)" HS_HF_NAMESPACE="$(_secret HS_HF_NAMESPACE)"
export VENICE_API_KEY="$(_secret VENICE_API_KEY)"
export HS_CAMPUS=vast HF_HOME="${HF_HOME:-D:\hf-cache}" PYTHONIOENCODING=utf-8
export HS_CAMPUS_PYTHON="${HS_CAMPUS_PYTHON:-D:\hedgeschool-work\.venv-campus\Scripts\python.exe}"
export HEDGESCHOOL_OWNER_TOKEN="${HEDGESCHOOL_OWNER_TOKEN:-$(python -c 'import secrets;print(secrets.token_hex(16))')}"
if [ -f runs/.brains.json ]; then
  eval "$(python -c 'import json;s=json.load(open("runs/.brains.json"));print("export HS_LLM_PROVIDER=vast HS_VAST_LLM_URL=%s/v1 HS_VAST_LLM_KEY=%s HS_VAST_LLM_MODEL=inkling-2-mini HS_BRAINS_DPH=%s" % (s.get("url",""), s["key"], s["offer"]["dph"]))')"
fi
echo "owner token: $HEDGESCHOOL_OWNER_TOKEN  campus: $HS_CAMPUS  brains: ${HS_LLM_PROVIDER:-venice}"
