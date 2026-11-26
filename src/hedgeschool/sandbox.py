"""Run code the faculty wrote (data generators, graders, reward functions).

Each call runs in a fresh `python -I` child process with an audit hook that
refuses network access, process spawning, native loading and writes outside
its working directory. Wall-clock and memory limits are enforced from the
parent. A failure is reported as a failure; nothing is ever substituted for
a result that did not come back.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil
from pydantic import BaseModel

RUNNER = r'''
import json, os, sys, traceback
job_path, out_path, workdir = sys.argv[1], sys.argv[2], os.path.realpath(sys.argv[3])
job = json.load(open(job_path, encoding="utf-8"))
out_f = open(out_path, "w", encoding="utf-8")  # opened before the hook goes in
DENY_READ = [os.path.realpath(d) for d in job.get("deny_read") or []]

BLOCK_PREFIXES = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
                  "os.fork", "os.kill", "ctypes.", "urllib.Request", "http.client.", "winreg.", "shutil.rmtree")
def hook(event, args):
    if event.startswith(BLOCK_PREFIXES):
        raise PermissionError(f"blocked: {event}")
    if event == "open":
        path, mode = args[0], args[1] if len(args) > 1 else "r"
        writing = isinstance(mode, str) and any(c in mode for c in "wax+")
        if isinstance(args[2] if len(args) > 2 else None, int) and (args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
            writing = True
        if writing and isinstance(path, (str, bytes)):
            p = os.path.realpath(path if isinstance(path, str) else path.decode())
            if not (p == workdir or p.startswith(workdir + os.sep)):
                raise PermissionError(f"blocked: write outside workdir ({p})")
    if event == "open" and DENY_READ and isinstance(args[0], (str, bytes)):
        p = os.path.realpath(args[0] if isinstance(args[0], str) else args[0].decode())
        if any(p == d or p.startswith(d + os.sep) for d in DENY_READ):
            raise PermissionError("blocked: read of a protected path")
    if event in ("os.listdir", "os.scandir") and DENY_READ and args and isinstance(args[0], (str, bytes)):
        p = os.path.realpath(args[0] if isinstance(args[0], str) else args[0].decode())
        if any(p == d or p.startswith(d + os.sep) for d in DENY_READ):
            raise PermissionError("blocked: listing a protected path")
    if event in ("os.remove", "os.rename", "os.mkdir", "os.rmdir"):
        p = os.path.realpath(str(args[0]))
        if not p.startswith(workdir):
            raise PermissionError(f"blocked: {event} outside workdir")

result = {"ok": False}
try:
    ns = {"__name__": "faculty_code"}
    code = compile(job["code"], "faculty_code.py", "exec")
    sys.addaudithook(hook)
    os.chdir(workdir)
    exec(code, ns)
    fn = ns[job["entry"]]
    if job.get("map_over") is not None:
        values, errors, first = [], 0, None
        for kw in job["map_over"]:
            try:
                values.append(fn(**kw))
            except PermissionError:
                raise
            except Exception as exc:
                errors += 1
                first = first or f"{type(exc).__name__}: {exc}"
                values.append(None)
        result = {"ok": True, "value": values, "item_errors": errors, "first_item_error": first}
    else:
        result = {"ok": True, "value": fn(**job["args"])}
except PermissionError as exc:
    result = {"ok": False, "error": str(exc)}
except BaseException as exc:
    result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1500:]}
sys.stdout.flush()
json.dump(result, out_f, default=str)
out_f.close()
'''


class SandboxResult(BaseModel):
    ok: bool
    value: Any = None
    error: str | None = None
    item_errors: int = 0
    first_item_error: str | None = None
    stdout: str = ""
    seconds: float = 0.0


def run_py(code: str, entry: str, args: dict[str, Any], *, map_over: list[dict[str, Any]] | None = None,
           timeout_s: float = 20.0, mem_mb: int = 1024, workdir: Path | None = None,
           deny_read: list[Path] | None = None) -> SandboxResult:
    workdir = Path(workdir or tempfile.mkdtemp(prefix="hs-sbx-")).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hs-job-") as tmp:
        tmpd = Path(tmp)
        (tmpd / "runner.py").write_text(RUNNER, encoding="utf-8")
        (tmpd / "job.json").write_text(json.dumps({"code": code, "entry": entry, "args": args, "map_over": map_over,
                                                          "deny_read": [str(Path(d).resolve()) for d in (deny_read or [])]}),
                                       encoding="utf-8")
        out = tmpd / "out.json"
        t0 = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-I", str(tmpd / "runner.py"), str(tmpd / "job.json"), str(out), str(workdir)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=workdir,
        )
        ps = psutil.Process(proc.pid)
        error = None
        while proc.poll() is None:
            if time.monotonic() - t0 > timeout_s:
                error = "timeout"
            else:
                try:
                    if ps.memory_info().rss > mem_mb * 1024 * 1024:
                        error = f"memory over {mem_mb} MB"
                except psutil.Error:
                    pass
            if error:
                proc.kill()
                break
            time.sleep(0.05)
        stdout = (proc.communicate()[0] or b"").decode("utf-8", "replace")[-4000:]
        secs = round(time.monotonic() - t0, 3)
        if error:
            return SandboxResult(ok=False, error=error, stdout=stdout, seconds=secs)
        if not out.exists():
            return SandboxResult(ok=False, error=f"no result (exit {proc.returncode})", stdout=stdout, seconds=secs)
        data = json.loads(out.read_text(encoding="utf-8"))
        return SandboxResult(**data, stdout=stdout, seconds=secs) if "trace" not in data else SandboxResult(
            ok=False, error=data["error"], stdout=stdout + "\n" + data["trace"], seconds=secs)
