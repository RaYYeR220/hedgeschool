"""One run of the school: from a one-line request to a graded graduate and a receipt.

Phases: syllabus -> exam + training code (written independently) -> double-entry
check -> sealed exam + controls -> base and reference sit the exam -> training
data -> procurement -> supervised training (relocating on eviction) -> freeze ->
the graduate sits the exam -> receipt.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .exam_store import ExamStore
from .faculty.base import Agent
from .faculty.roles import CHARTERS, RentArgs, build_registry
from .ledger import Ledger
from .log import Event, RunLog
from .policy import ApprovalQueue, Policy, PolicyConfig
from .skillcode import double_entry, generate, grade_many, normalize
from .vast import default_query, search_offers


class Campus(Protocol):
    name: str

    async def launch(self, run_id: str, bundle: dict[str, Any], files: dict[str, Path], *, offer: dict[str, Any] | None,
                     bid: float | None, interruptible: bool, resume: bool) -> dict[str, Any]: ...

    async def poll(self, job: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]: ...

    async def fetch_final(self, job: dict[str, Any], dest: Path) -> Path: ...

    async def stop(self, job: dict[str, Any]) -> None: ...


class Evaluator(Protocol):
    async def complete(self, adapter: Path | None, prompts: list[str], max_new_tokens: int) -> list[str]: ...


@dataclass
class SchoolConfig:
    cap_usd: float = 3.0
    exam_n: int = 200
    probe_n: int = 120
    student: str = "Qwen/Qwen3.5-0.8B"
    double_entry_bar: float = 0.98
    max_revisions: int = 2
    poll_s: float = 20.0
    tutor_check_every_s: float = 600.0


class RunFailed(RuntimeError):
    pass


class School:
    def __init__(self, run_id: str, root: Path, cfg: SchoolConfig, *, llm_for: Any, campus: Campus,
                 evaluator: Evaluator, reference: Any | None = None, vast: Any | None = None,
                 policy_cfg: PolicyConfig | None = None, resources: list[str] | None = None):
        self.run_id, self.cfg = run_id, cfg
        self.dir = Path(root) / run_id
        self.log = RunLog(self.dir / "log.jsonl", run_id)
        self.ledger = Ledger(self.log, cfg.cap_usd)
        pcfg = policy_cfg or PolicyConfig()
        self.policy = Policy(pcfg)
        self.queue = ApprovalQueue(self.log, timeout_s=pcfg.approval_timeout_s)
        self.exam = ExamStore(self.dir / "exam")
        self.tutor_dir = (self.dir / "tutor").resolve()
        self.tutor_dir.mkdir(parents=True, exist_ok=True)
        self.campus, self.evaluator, self.reference, self.vast = campus, evaluator, reference, vast
        self.resources = resources or []
        self.resource_note = ""
        self.state: dict[str, Any] = {}
        self.counters: dict[str, int] = {}
        self.market: list[dict[str, Any]] = []
        self.job: dict[str, Any] | None = None
        self.jobs: list[dict[str, Any]] = []
        self.metrics: list[dict[str, Any]] = []
        self.evicted = False
        self.watchdog: Any = None
        self.registry = build_registry(self)
        self.agents = {
            role: Agent(role, CHARTERS[role], llm_for(role), self.registry, self.log, self.policy, self.queue,
                        self.ledger, private=(role == "examiner"))
            for role in ("dean", "examiner", "tutor", "bursar")
        }

    # ---- helpers -------------------------------------------------------------------------
    def bump(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    def context_for(self, role: str, n: int = 20) -> str:
        lines = []
        for e in self.log.events():
            priv = e.payload.get("private")
            if priv and priv != role:
                continue
            lines.append(_oneline(e))
        return "\n".join(lines[-n:]) or "(empty)"

    def _examiner_missing(self) -> str | None:
        if not self.exam.generator():
            return "no accepted exam generator"
        if not self.exam.grader():
            return "no accepted grader for the current generator"
        return None

    def _tutor_missing(self) -> str | None:
        missing = [k for k in ("train_generator", "reward", "recipe") if k not in self.state]
        return f"still missing: {', '.join(missing)}" if missing else None

    def syllabus_text(self) -> str:
        return json.dumps(self.state["syllabus"], indent=1, ensure_ascii=False)

    def metrics_summary(self) -> dict[str, Any]:
        sft = [m for m in self.metrics if m.get("phase") == "sft"]
        grpo = [m for m in self.metrics if m.get("phase") == "grpo"]
        out: dict[str, Any] = {"spent_usd": round(self.ledger.spent(), 4), "cap_usd": self.ledger.cap_usd,
                               "recipe": self.state.get("recipe")}
        if sft:
            out["sft"] = {"steps_done": sft[-1].get("step"), "first_loss": sft[0].get("loss"), "last_loss": sft[-1].get("loss")}
        if grpo:
            rewards = [m.get("reward_mean") for m in grpo if m.get("reward_mean") is not None]
            out["grpo"] = {"steps_done": grpo[-1].get("step"), "reward_first": rewards[:3], "reward_last": rewards[-3:]}
        return out

    # ---- market + rental ---------------------------------------------------------------------
    async def market_search(self, gpu_names: list[str] | None, max_dph: float | None, min_vram_gb: float,
                            interruptible: bool, limit: int) -> dict[str, Any]:
        q = default_query()
        if gpu_names:
            q["gpu_name"] = {"in": gpu_names}
        q["gpu_ram"] = {"gte": int(min_vram_gb * 1024)}
        if interruptible:
            q["type"] = "bid"
            q["order"] = [["min_bid", "asc"]]
        offers = await search_offers(q)
        held = {j["offer"].get("machine_id") for j in self.jobs if j.get("offer")}
        rows = []
        for o in offers:
            price = (o.min_bid or o.dph) if interruptible else o.dph
            if max_dph is not None and price > max_dph:
                continue
            if o.transfer_usd_per_tb > 10 or (o.machine_id and o.machine_id in held):
                continue  # a lesson moves a few GB of weights and checkpoints; skip hosts that bill heavily for it
            rows.append({"offer_id": o.id, "gpu_name": o.gpu_name, "vram_gb": o.gpu_ram_gb,
                         "price_per_hour": round(price, 4), "on_demand_per_hour": round(o.dph, 4),
                         "reliability": round(o.reliability, 3), "perf_per_dollar": round(o.dlperf_per_dph, 1),
                         "inet_down_mbps": round(o.inet_down), "where": o.geolocation, "cuda": o.cuda_max_good,
                         "transfer_usd_per_tb": o.transfer_usd_per_tb, "machine_id": o.machine_id})
        rows = rows[:limit]
        self.market = rows
        self.log.append("bursar", "market.snapshot", {"interruptible": interruptible, "n": len(rows), "offers": rows})
        return {"offers": rows, "budget_remaining_usd": round(self.ledger.remaining(), 4)}

    async def rent(self, a: RentArgs) -> dict[str, Any]:
        offer = next((o for o in self.market if o["offer_id"] == a.offer_id), None)
        if offer is None:
            raise ValueError("that offer id is not in the latest market_search results; search again")
        bundle, files = self.state["bundle"], self.state["bundle_files"]
        job = await self.campus.launch(self.run_id, bundle, files, offer=offer, bid=a.bid if a.interruptible else None,
                                       interruptible=a.interruptible, resume=bool(self.jobs))
        job.update({"offer": offer, "interruptible": a.interruptible, "price_per_hour": a.price_per_hour,
                    "started_at": time.time(), "backend": self.campus.name})
        self.job = job
        self.jobs.append(job)
        self.evicted = False
        self.log.append("campus", "campus.launch", {"backend": self.campus.name, "instance_id": job.get("instance_id"),
                                                    "gpu_name": offer["gpu_name"], "where": offer["where"],
                                                    "price_per_hour": a.price_per_hour, "interruptible": a.interruptible,
                                                    "resume": len(self.jobs) > 1})
        if self.watchdog and job.get("instance_id"):
            self.watchdog.track(job["instance_id"], a.price_per_hour, a.interruptible, "lesson")
        return {"instance_id": job.get("instance_id"), "status": "starting"}

    async def bench_offers(self, offer_ids: list[int], interruptible: bool) -> dict[str, Any]:
        offers = [o for o in self.market if o["offer_id"] in offer_ids]
        if len(offers) != len(offer_ids):
            raise ValueError("benchmark only offers from the latest market_search results")
        if not hasattr(self.campus, "bench"):
            return {"skipped": f"the {self.campus.name} campus cannot rent benchmark machines"}
        bundle, files = self.state["bundle"], self.state["bundle_files"]
        ids = await asyncio.gather(*(self.campus.bench(self.run_id, bundle, files, o,
                                                       o["price_per_hour"] if interruptible else None) for o in offers))
        for iid, o in zip(ids, offers):
            self.log.append("campus", "bench.launch", {"instance_id": iid, "gpu_name": o["gpu_name"], "where": o["where"],
                                                       "price_per_hour": o["price_per_hour"]})
            if self.watchdog:
                self.watchdog.track(iid, o["price_per_hour"], interruptible, "bench")
        results: dict[int, dict[str, Any]] = {}
        deadline = time.time() + 20 * 60
        while len(results) < len(ids) and time.time() < deadline:
            await asyncio.sleep(self.cfg.poll_s)
            if self.watchdog:
                await self.watchdog.tick()
            for iid, o in zip(ids, offers):
                if iid in results:
                    continue
                r = await self.campus.bench_result(iid)
                if r is None:
                    continue
                results[iid] = r
                if self.watchdog and iid in self.watchdog.tracked:
                    await self.watchdog._destroy(self.watchdog.tracked[iid], "benchmark finished")
        rows = []
        for iid, o in zip(ids, offers):
            r = results.get(iid) or {"error": "no result in 20 minutes"}
            row = {"offer_id": o["offer_id"], "gpu_name": o["gpu_name"], "where": o["where"],
                   "price_per_hour": o["price_per_hour"], "listed_perf_per_dollar": o["perf_per_dollar"]}
            if "step_s" in r:
                row.update(step_s=r["step_s"], tokens_per_s=r.get("tokens_per_s"),
                           usd_per_1k_steps=round(o["price_per_hour"] * r["step_s"] * 1000 / 3600, 4))
            else:
                row["error"] = r.get("error")
            rows.append(row)
            if self.watchdog and iid in self.watchdog.tracked:
                await self.watchdog._destroy(self.watchdog.tracked[iid], "benchmark window closed")
        rows.sort(key=lambda x: x.get("usd_per_1k_steps", 1e9))
        self.log.append("bursar", "bench.result", {"rows": rows})
        return {"measured": rows}

    async def drill_evict(self, by: str) -> dict[str, Any]:
        """The owner pulls the machine out from under the lesson, the way a higher bid would."""
        if not self.job or not self.job.get("instance_id") or not self.vast:
            raise RuntimeError("no rented lesson to evict")
        iid = self.job["instance_id"]
        self.log.append("owner", "drill.evict", {"instance_id": iid, "by": by,
                                                 "note": "eviction drill: the machine is stopped as if outbid"})
        await self.vast.stop(iid)
        return {"stopped": iid}

    def _on_evicted(self, tracked: Any) -> None:
        self.evicted = True

    # ---- exam -----------------------------------------------------------------------------
    def few_shot_prefix(self, k: int = 3) -> str:
        """Solved examples drawn from the exam generator with a different seed (never exam items)."""
        if "few_shot" not in self.state:
            chk = generate(self.exam.generator() or "", k, self.exam.probe_seed + 99, self.exam.workdir)
            self.state["few_shot"] = "".join(f"Example {i + 1}:\n{x['prompt']}\nAnswer: {x['answer']}\n\n"
                                             for i, x in enumerate(chk.items))
        return "Here are solved examples of this task.\n\n" + self.state["few_shot"] + "Now solve this one.\n\n"

    async def sit_exam(self, who: str, adapter: Path | None = None, shots: int = 0) -> dict[str, Any]:
        items = self.exam.items()
        prefix = self.few_shot_prefix(shots) if shots else ""
        prompts = [prefix + x["prompt"] for x in items]
        who = f"{who}+{shots}shot" if shots else who
        t0 = time.time()
        if who.startswith("reference"):
            completions = await self.reference.complete(prompts)
            self.ledger.charge("llm", self.reference.take_cost(), {"role": "reference"})
        else:
            completions = await self.evaluator.complete(adapter, prompts, 96)
        grader = self.exam.grader()
        assert grader
        scores, err = grade_many(grader, [(x["prompt"], c) for x, c in zip(items, completions)], self.exam.workdir)
        if not scores:
            raise RunFailed(f"grading failed: {err}")
        acc = sum(s or 0 for s in scores) / len(scores)
        rows = [{"id": x["id"], "completion": c, "score": s} for x, c, s in zip(items, completions, scores)]
        (self.exam.root / f"answers-{who}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        res = {"who": who, "accuracy": round(acc, 4), "n": len(items), "seconds": round(time.time() - t0, 1)}
        self.log.append("examiner", "exam.sat", res)
        return res

    # ---- the run ----------------------------------------------------------------------------
    async def _phase(self, name: str) -> None:
        self._charge_brains()
        self.log.append("school", "phase", {"name": name, "spent_usd": round(self.ledger.spent(), 4)})

    def _charge_brains(self) -> None:
        """When the faculty runs on our own rented GPU, bill this run for the time it used it."""
        dph = float(os.environ.get("HS_BRAINS_DPH") or 0)
        now = time.time()
        last = self.state.setdefault("brains_billed_at", now)
        if dph and now > last:
            self.ledger.charge("vast.brains", dph * (now - last) / 3600, {"dph": dph})
        self.state["brains_billed_at"] = now

    async def run(self, request: str) -> dict[str, Any]:
        self.log.append("school", "run.start", {"request": request, "cap_usd": self.cfg.cap_usd,
                                                "student": self.cfg.student,
                                                "models": {r: a.llm.model for r, a in self.agents.items()}})
        try:
            await self._load_resources()
            await self._syllabus_and_code(request)
            await self._seal_and_baseline()
            await self._prepare_training()
            await self._procure("Rent a machine for the lesson.")
            await self._supervise()
            adapter = await self._freeze()
            grad = await self.sit_exam("graduate", adapter)
            return await self._receipt(grad)
        except Exception as exc:
            self.log.append("school", "run.failed", {"error": repr(exc)[-1800:]})
            if self.watchdog:
                await self.watchdog.destroy_all("run ended")
            raise

    async def _load_resources(self) -> None:
        if not self.resources:
            return
        from . import resources as res

        src = self.dir / "resources"
        notes = []
        for name in self.resources:
            info = await res.build(name, src)
            self.log.append("school", "resource.loaded", {"name": name, **{k: v for k, v in info.items() if k != "gpus"},
                                                          "gpus": info.get("gpus")})
            notes.append(f"{info['file']}: {info['note']}; {info['rows']} rows with fields {info['fields']}")
        for dest in (self.exam.workdir, self.exam.workdir / "double-entry", self.tutor_dir):
            shutil.copytree(src, dest / "resources", dirs_exist_ok=True)
        self.resource_note = ("Reference files your generator code may read (read-only, path relative to the working "
                              "directory, standard json module): " + " | ".join(notes) + ". Build prompts from these "
                              "real rows. Graders must still judge from the prompt text alone.")

    async def _syllabus_and_code(self, request: str) -> None:
        await self._phase("syllabus")
        dean = self.agents["dean"]
        await dean.run_until_done(
            f"Write the syllabus for this request: \"{request}\". Budget cap ${self.cfg.cap_usd:.2f}. {self.resource_note}",
            lambda: self.context_for("dean"), max_steps=6)
        if "syllabus" not in self.state:
            raise RunFailed("no syllabus")
        for rev in range(self.cfg.max_revisions + 1):
            await self._phase("exam+lessons")
            syl = self.syllabus_text() + ("\n\n" + self.resource_note if self.resource_note else "")
            await asyncio.gather(
                self.agents["examiner"].run_until_done(
                    f"Implement the hidden exam for this syllabus (revision {rev}):\n{syl}",
                    lambda: self.context_for("examiner"), max_steps=12, check=self._examiner_missing),
                self.agents["tutor"].run_until_done(
                    f"Implement the training generator, the reward and the recipe for this syllabus (revision {rev}):\n{syl}",
                    lambda: self.context_for("tutor"), max_steps=14, check=self._tutor_missing),
            )
            if not (self.exam.generator() and self.exam.grader()):
                raise RunFailed("the examiner did not produce a working exam")
            if not all(k in self.state for k in ("train_generator", "reward", "recipe")):
                raise RunFailed("the tutor did not produce generator, reward and recipe")
            await self._phase("double-entry")
            e_chk = generate(self.exam.generator() or "", self.cfg.probe_n, self.exam.probe_seed + 2,
                             self.exam.workdir)
            t_chk = generate(self.state["train_generator"], self.cfg.probe_n, 9, self.tutor_dir,
                             deny=[self.exam.root])
            if not e_chk.ok or not t_chk.ok:
                # a generator that only worked for the seed it was checked with goes back to its author
                if rev == self.cfg.max_revisions:
                    raise RunFailed("a generator keeps failing on fresh seeds")
                if not e_chk.ok:
                    self.exam.clear_grader()
                    (self.exam.root / "generator.py").unlink(missing_ok=True)
                    self.agents["examiner"]._feedback(f"Your exam generator failed on a fresh seed: {e_chk.problem}. Fix it.")
                if not t_chk.ok:
                    self.state.pop("train_generator", None)
                    self.state.pop("reward", None)
                    self.agents["tutor"]._feedback(f"Your training generator failed on a fresh seed: {t_chk.problem}. Fix it.")
                self.log.append("school", "double_entry.generator_failed",
                                {"examiner": None if e_chk.ok else "failed", "tutor": t_chk.problem})
                continue
            e_items, t_items = e_chk.items, t_chk.items
            de = double_entry(e_items, self.exam.grader() or "", t_items, self.state["reward"],
                              self.exam.workdir / "double-entry")
            self.log.append("school", "double_entry", {
                "agreement": de.agreement, "n_pairs": de.n_pairs, "passed": de.passed(self.cfg.double_entry_bar),
                "examiner_self": de.examiner_self, "tutor_self": de.tutor_self,
                "tutor_on_examiner_answers": de.tutor_on_examiner_answers,
                "examiner_on_tutor_answers": de.examiner_on_tutor_answers,
                "mismatches_tutor_side": de.mismatches_tutor_side})
            if de.mismatches_examiner_side:
                self.log.append("school", "double_entry.examiner_side",
                                {"mismatches": de.mismatches_examiner_side, "private": "examiner"})
            if de.passed(self.cfg.double_entry_bar):
                return
            if rev == self.cfg.max_revisions:
                raise RunFailed(f"double entry still failing after {rev} revisions (agreement {de.agreement:.0%})")
            culprit = None if de.ambiguous(self.cfg.double_entry_bar) else de.bad_generator(self.cfg.double_entry_bar)
            if culprit:
                # the graders agree with each other; one generator writes answers its own rule rejects
                examples = de.bad_answers_tutor_side if culprit == "tutor" else de.bad_answers_examiner_side
                self.log.append("school", "double_entry.bad_answers",
                                {"side": culprit, "examples": examples,
                                 **({"private": "examiner"} if culprit == "examiner" else {})})
                if culprit == "tutor":
                    self.state.pop("train_generator", None)
                    self.state.pop("reward", None)
                else:
                    self.exam.clear_grader()
                    (self.exam.root / "generator.py").unlink(missing_ok=True)
                self.agents[culprit]._feedback(
                    "Both graders agree that some answers your generator writes are wrong under the syllabus "
                    f"rule. Examples: {json.dumps(examples)[:2500]}. Fix the generator so every answer it writes "
                    "follows the rule exactly, then resubmit the generator and the grader/reward.")
                continue
            await self._phase("revise-syllabus")
            await dean.run_until_done(
                "The two independently written graders disagree on these cases (tutor-side examples): "
                f"{json.dumps(de.mismatches_tutor_side)[:2500]}. Agreement {de.agreement:.1%}. Rewrite the syllabus "
                "so the decision rule leaves no room for these differences.",
                lambda: self.context_for("dean"), max_steps=4)

    async def _seal_and_baseline(self) -> None:
        await self._phase("seal-exam")
        info = self.exam.seal(self.cfg.exam_n)
        self.log.append("examiner", "exam.sealed", info)
        if info["gold_pass_rate"] < 0.99:
            raise RunFailed("the exam's own answers do not pass its grader")
        await self._phase("baseline")
        # the bar: the same student prompted with solved examples, and a 34x larger model with and without them
        await self.sit_exam("base")
        await self.sit_exam("base", shots=3)
        if self.reference is not None:
            await self.sit_exam("reference")
            await self.sit_exam("reference", shots=3)

    async def _prepare_training(self) -> None:
        await self._phase("training-data")
        r = self.state["recipe"]
        gen = self.state["train_generator"]
        sft = generate(gen, r["sft_rows"], 101, self.tutor_dir, deny=[self.exam.root], timeout_s=180)
        grpo = generate(gen, max(64, r["grpo_steps"] * 2), 202, self.tutor_dir, deny=[self.exam.root], timeout_s=180)
        if not sft.ok or not grpo.ok:
            raise RunFailed(f"training data generation failed: {sft.problem or grpo.problem}")
        exam_prompts = {normalize(x["prompt"]) for x in self.exam.items()}
        dups = sum(1 for x in sft.items + grpo.items if normalize(x["prompt"]) in exam_prompts)
        data_dir = self.dir / "bundle"
        data_dir.mkdir(parents=True, exist_ok=True)
        _jsonl(data_dir / "sft.jsonl", [{"prompt": x["prompt"], "completion": x["answer"]} for x in sft.items])
        _jsonl(data_dir / "grpo.jsonl", [{"prompt": x["prompt"], "meta": {}} for x in grpo.items])
        reward_code = self.state["reward"] + "\n\ndef reward(prompt, completion, meta):\n    return float(grade(prompt, completion))\n"
        bundle = {
            "student": self.cfg.student,
            "sft": {"rows": "sft.jsonl", "steps": r["sft_steps"], "lr": r["sft_lr"], "batch": 8},
            "grpo": {"prompts": "grpo.jsonl", "reward_code": reward_code, "steps": r["grpo_steps"],
                     "num_generations": r["num_generations"], "lr": r["grpo_lr"],
                     "max_completion_tokens": r["max_completion_tokens"]},
            "lora": {"r": r["lora_r"], "alpha": 2 * r["lora_r"]},
            "ckpt_every": 50,
        }
        self.state["bundle"] = bundle
        self.state["bundle_files"] = {"sft.jsonl": data_dir / "sft.jsonl", "grpo.jsonl": data_dir / "grpo.jsonl"}
        self.log.append("tutor", "train.data", {"sft_rows": len(sft.items), "grpo_prompts": len(grpo.items),
                                                "duplicates_with_exam": dups, "examples": sft.preview[:2]})

    async def _procure(self, goal: str) -> None:
        await self._phase("procure")
        r = self.state["recipe"]
        hint = (f"{goal} Recipe: {r['sft_steps']} SFT steps + {r['grpo_steps']} GRPO steps x {r['num_generations']} "
                f"generations on a 0.8B student. Budget remaining ${self.ledger.remaining():.2f}.")
        before = len(self.jobs)
        await self.agents["bursar"].run_until_done(hint, lambda: self.context_for("bursar"), max_steps=16)
        if len(self.jobs) == before:
            raise RunFailed("no machine was rented")

    async def _supervise(self) -> None:
        await self._phase("lesson")
        last_check = time.time()
        seen: set[tuple[Any, Any]] = set()
        while True:
            assert self.job
            if self.watchdog:
                try:
                    await self.watchdog.tick()
                except Exception as exc:
                    self.log.append("watchdog", "watchdog.error", {"error": repr(exc)[:300]})
            if self.evicted:
                self.log.append("school", "lesson.evicted", {"instance_id": self.job.get("instance_id")})
                await self._procure("The lesson was evicted (outbid). Rent another machine; it resumes from the last checkpoint.")
                continue
            status, new = await self.campus.poll(self.job)
            for m in new:
                # a resumed lesson replays steps on a new machine; keep its own events (job id in the key)
                key = (self.job.get("job_id"), m.get("phase"), m.get("step"), m.get("event"), m.get("msg"))
                if key in seen:
                    continue
                seen.add(key)
                self.metrics.append(m)
                self.log.append("campus", "train.metric", m)
                if self.watchdog and self.job.get("instance_id"):
                    self.watchdog.note_activity(self.job["instance_id"])
            if status == "done":
                return
            if status == "failed":
                raise RunFailed("training failed on the worker")
            if self.state.get("stop_requested"):
                self.log.append("tutor", "lesson.stopped", {"reason": self.state["stop_requested"]})
                return
            if time.time() - last_check > self.cfg.tutor_check_every_s and self.metrics:
                last_check = time.time()
                await self.agents["tutor"].step(
                    "Training is running. Call read_metrics, then either let it continue (no action, done=true) or "
                    "stop_training if the curves show a real problem.", self.context_for("tutor"))
            await asyncio.sleep(self.cfg.poll_s)

    async def _freeze(self) -> Path:
        await self._phase("freeze")
        assert self.job
        adapter = await self.campus.fetch_final(self.job, self.dir / "graduate")
        h = hashlib.sha256()
        files = sorted(p for p in adapter.rglob("*") if p.is_file())
        for p in files:
            h.update(p.relative_to(adapter).as_posix().encode())
            h.update(p.read_bytes())
        self.state["graduate_sha256"] = h.hexdigest()
        self.log.append("school", "graduate.frozen", {"sha256": h.hexdigest(), "files": len(files)})
        await self.campus.stop(self.job)
        if self.watchdog:
            self.watchdog.tracked.pop(self.job.get("instance_id"), None)  # campus.stop already destroyed it
            await self.watchdog.destroy_all("lesson finished")
        return adapter

    async def _receipt(self, grad: dict[str, Any]) -> dict[str, Any]:
        await self._phase("receipt")
        by_source: dict[str, float] = {}
        for e in self.log.events():
            if e.kind == "ledger.charge":
                by_source[e.payload["source"]] = by_source.get(e.payload["source"], 0.0) + e.payload["usd"]
        sat = {e.payload["who"]: e.payload["accuracy"] for e in self.log.events() if e.kind == "exam.sat"}
        receipt = {
            "skill": self.state["syllabus"]["skill_name"],
            "scores": sat,
            "spent_usd": round(self.ledger.spent(), 4),
            "by_source": {k: round(v, 4) for k, v in by_source.items()},
            "machines": [{"backend": j.get("backend"), "gpu_name": j["offer"]["gpu_name"], "where": j["offer"]["where"],
                          "price_per_hour": j["price_per_hour"], "interruptible": j["interruptible"]} for j in self.jobs],
            "relocations": max(0, len(self.jobs) - 1),
            "graduate_sha256": self.state.get("graduate_sha256"),
            "exam": self.exam.seal_info() | {"seed": None},
            "log_head": self.log.head(),
        }
        self.log.append("school", "receipt", receipt)
        receipt["log_head"] = self.log.head()
        return receipt


def _jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def _oneline(e: Event) -> str:
    p = {k: v for k, v in e.payload.items() if k != "private"}
    body = json.dumps(p, ensure_ascii=False, default=str)
    if len(body) > 300:
        body = body[:300] + "..."
    return f"#{e.seq} [{e.actor}] {e.kind} {body}"
