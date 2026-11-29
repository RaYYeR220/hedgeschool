"""Where lessons physically run.

VastCampus rents a Vast.ai instance, ships the lesson bundle through a private
Hugging Face repo (which also holds the checkpoints, so an evicted lesson can
resume on any other machine) and reads training metrics from the instance log.
LocalCampus runs the same worker script on this machine's GPU, for development.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
from pathlib import Path
from typing import Any

from .vast import LABEL_PREFIX, VastClient

ROOT = Path(__file__).resolve().parents[2]
CAMPUS_DIR = ROOT / "campus"
METRIC = "HSMETRIC "


def parse_metrics(text: str) -> list[dict[str, Any]]:
    out = []
    for line in text.splitlines():
        i = line.find(METRIC)
        if i < 0:
            continue
        try:
            out.append(json.loads(line[i + len(METRIC):]))
        except json.JSONDecodeError:
            continue
    return out


def campus_python() -> str:
    return os.environ.get("HS_CAMPUS_PYTHON", sys.executable)


def _local_bundle(bundle: dict[str, Any], files: dict[str, Path], out_dir: Path) -> dict[str, Any]:
    b = json.loads(json.dumps(bundle))
    b["sft"]["rows"] = str(files["sft.jsonl"])
    b["grpo"]["prompts"] = str(files["grpo.jsonl"])
    b["out_dir"] = str(out_dir)
    b["hf_repo"] = None
    b["use_vllm"] = False
    return b


class LocalCampus:
    name = "local"

    async def launch(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path], *, offer: dict[str, Any] | None,
                     bid: float | None, interruptible: bool, resume: bool) -> dict[str, Any]:
        work = Path(files["sft.jsonl"]).parent.parent / "campus-local"
        work.mkdir(parents=True, exist_ok=True)
        b = _local_bundle(bundle, files, work / "out")
        (work / "bundle.json").write_text(json.dumps(b), encoding="utf-8")
        log = open(work / "train.log", "ab")
        cmd = [campus_python(), str(CAMPUS_DIR / "train.py"), "--bundle", str(work / "bundle.json")]
        if resume:
            cmd.append("--resume")
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=work)
        return {"job_id": f"local-{proc.pid}", "instance_id": None, "proc": proc, "work": str(work), "offset": 0}

    async def poll(self, job: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        path = Path(job["work"]) / "train.log"
        with open(path, "rb") as f:
            f.seek(job["offset"])
            chunk = f.read().decode("utf-8", "replace")
            job["offset"] = f.tell()
        metrics = parse_metrics(chunk)
        code = job["proc"].poll()
        if code is None:
            return "running", metrics
        done = (Path(job["work"]) / "out" / "final").exists()
        return ("done" if code == 0 and done else "failed"), metrics

    async def fetch_final(self, job: dict[str, Any], dest: Path) -> Path:
        src = Path(job["work"]) / "out" / "final"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        return dest

    async def stop(self, job: dict[str, Any]) -> None:
        if job["proc"].poll() is None:
            job["proc"].terminate()


class VastCampus:
    name = "vast"

    def __init__(self, client: VastClient, hf_token: str, hf_namespace: str,
                 image: str = "pytorch/pytorch:2.14.0-cuda13.0-cudnn9-runtime", disk_gb: int = 32):
        self.client, self.hf_token, self.ns = client, hf_token, hf_namespace
        self.image, self.disk_gb = image, disk_gb
        self._uploaded: set[str] = set()
        self._upload_lock = threading.Lock()  # two machines benchmarked at once must not upload the bundle twice

    def repo(self, run_id: str) -> str:
        return f"{self.ns}/hedgeschool-{run_id}"

    @staticmethod
    def url(repo: str, path: str) -> str:
        return f"https://huggingface.co/{repo}/resolve/main/{path}"

    def _upload_bundle(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path]) -> str:
        """Publish the lesson (training data, reward code, worker code) to the run's public repo.

        The hidden exam never goes here; it stays on the school's machine.
        """
        from huggingface_hub import HfApi

        with self._upload_lock:
            return self._upload_bundle_locked(run_id, bundle, files, HfApi(token=self.hf_token))

    def _upload_bundle_locked(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path], api: Any) -> str:
        repo = self.repo(run_id)
        if repo in self._uploaded:
            return repo
        api.create_repo(repo, private=False, exist_ok=True)
        staging = Path(files["sft.jsonl"]).parent / "upload"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        b = json.loads(json.dumps(bundle))
        b.update({"out_dir": "/workspace/hs/out", "hf_repo": repo, "use_vllm": False})
        b["sft"]["rows"] = self.url(repo, "bundle/sft.jsonl")
        b["grpo"]["prompts"] = self.url(repo, "bundle/grpo.jsonl")
        (staging / "bundle.json").write_text(json.dumps(b, indent=1), encoding="utf-8")
        for name, p in files.items():
            shutil.copy(p, staging / name)
        with tarfile.open(staging / "campus.tgz", "w:gz") as tar:
            for p in sorted(CAMPUS_DIR.iterdir()):
                if p.suffix in (".py", ".txt", ".sh"):
                    tar.add(p, arcname=f"campus/{p.name}")
        api.upload_folder(repo_id=repo, folder_path=str(staging), path_in_repo="bundle", commit_message="lesson bundle")
        if "bundle/bundle.json" not in api.list_repo_files(repo):
            raise RuntimeError("lesson bundle upload is incomplete")
        self._uploaded.add(repo)
        return repo

    async def launch(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path], *, offer: dict[str, Any] | None,
                     bid: float | None, interruptible: bool, resume: bool) -> dict[str, Any]:
        assert offer is not None
        repo = await asyncio.to_thread(self._upload_bundle, run_id, bundle, files)
        onstart = (CAMPUS_DIR / "onstart.sh").read_text(encoding="utf-8")
        env = {"HF_TOKEN": self.hf_token, "HS_BUNDLE_URL": self.url(repo, "bundle/bundle.json"),
               "HS_CAMPUS_URL": self.url(repo, "bundle/campus.tgz"),
               # if this school ever loses contact, the worker destroys itself after finishing
               "HS_EXIT": "destroy", "HS_IDLE_EXIT_S": "900"}
        iid = await self.client.create(int(offer["offer_id"]), image=self.image, onstart=onstart, disk_gb=self.disk_gb,
                                       env=env, label=f"{LABEL_PREFIX}{run_id}", bid=bid)
        return {"job_id": f"vast-{iid}", "instance_id": iid, "repo": repo}

    async def poll(self, job: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        try:
            text = await self.client.logs(job["instance_id"])
        except Exception:
            return "running", []
        metrics = parse_metrics(text)
        if any(m.get("phase") == "done" for m in metrics):
            return "done", metrics
        if any(m.get("phase") == "failed" or (m.get("phase") == "exit" and m.get("rc")) for m in metrics):
            return "failed", metrics
        return "running", metrics

    async def bench(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path], offer: dict[str, Any],
                    bid: float | None) -> int:
        """Rent a machine only to time a fixed training micro-run; it destroys itself afterwards."""
        repo = await asyncio.to_thread(self._upload_bundle, run_id, bundle, files)
        env = {"HS_MODE": "bench", "HS_CAMPUS_URL": self.url(repo, "bundle/campus.tgz"), "HS_EXIT": "destroy",
               "HF_TOKEN": self.hf_token}
        onstart = (CAMPUS_DIR / "onstart.sh").read_text(encoding="utf-8")
        return await self.client.create(int(offer["offer_id"]), image=self.image, onstart=onstart,
                                        disk_gb=self.disk_gb, env=env, label=f"{LABEL_PREFIX}{run_id}:bench", bid=bid)

    async def bench_result(self, instance_id: int) -> dict[str, Any] | None:
        try:
            text = await self.client.logs(instance_id)
        except Exception:
            return None
        for m in parse_metrics(text):
            if m.get("phase") == "bench":
                return m.get("result") or {"error": "no result"}
            if m.get("phase") == "exit" and m.get("rc"):
                return {"error": f"bench exited with {m.get('rc')}"}
        return None

    async def fetch_final(self, job: dict[str, Any], dest: Path) -> Path:
        from huggingface_hub import snapshot_download

        tmp = Path(await asyncio.to_thread(snapshot_download, repo_id=job["repo"], allow_patterns=["final/*"],
                                           token=self.hf_token, local_dir=str(dest.parent / "graduate-dl")))
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(tmp / "final", dest)
        return dest

    async def stop(self, job: dict[str, Any]) -> None:
        try:
            await self.client.destroy(job["instance_id"])
        except Exception:
            pass


class LocalEvaluator:
    """Sits the exam on this machine, so the hidden items never reach a rented host."""

    def __init__(self, student: str, workdir: Path):
        self.student, self.workdir = student, Path(workdir)

    async def complete(self, adapter: Path | None, prompts: list[str], max_new_tokens: int) -> list[str]:
        self.workdir.mkdir(parents=True, exist_ok=True)
        tag = "graduate" if adapter else "base"
        items, preds = self.workdir / f"{tag}-items.jsonl", self.workdir / f"{tag}-preds.jsonl"
        items.write_text("\n".join(json.dumps({"id": i, "prompt": p}) for i, p in enumerate(prompts)) + "\n",
                         encoding="utf-8")
        cmd = [campus_python(), str(CAMPUS_DIR / "evaluate.py"), "--model", self.student, "--items", str(items),
               "--out", str(preds), "--max_new_tokens", str(max_new_tokens)]
        if adapter:
            cmd += ["--adapter", str(adapter)]
        out = b""
        for attempt in range(2):
            env = dict(os.environ)
            if attempt:
                env["HF_HUB_OFFLINE"] = "1"  # the student is already cached; don't depend on the Hub twice
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                        stderr=asyncio.subprocess.STDOUT, env=env)
            out, _ = await proc.communicate()
            if proc.returncode == 0:
                break
        else:
            raise RuntimeError(f"evaluate.py failed: {out.decode(errors='replace')[-1500:]}")
        rows = {r["id"]: r["completion"] for r in map(json.loads, preds.read_text(encoding="utf-8").splitlines())}
        return [rows.get(i, "") for i in range(len(prompts))]
