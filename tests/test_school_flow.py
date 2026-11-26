import asyncio
import json
import re
from pathlib import Path

import pytest

from hedgeschool.llm import Usage
from hedgeschool.policy import PolicyConfig
from hedgeschool.school import School, SchoolConfig
from tests.test_skillcode import GEN_A, GEN_B, GRADE_A, GRADE_B_AGREES


class ScriptLLM:
    def __init__(self, model, turns):
        self.model, self.turns, self.usage = model, list(turns), Usage()

    async def chat(self, messages, **kw):
        self.usage.usd += 0.0005
        return json.dumps(self.turns.pop(0))


def t(tool=None, args=None, done=False):
    return {"thought": "x", "say": None, "action": {"tool": tool, "args": args or {}} if tool else None, "done": done}


SYL = {"skill_name": "add-two", "summary": "add two integers", "input_format": "Add A and B.",
       "output_format": "the number only", "decision_rule": "A+B", "examples": [{"prompt": "Add 1 and 2.", "answer": "3"}],
       "success_bar": ">= 90%", "budget_usd": 2.0}
RECIPE = {"sft_rows": 300, "sft_steps": 50, "grpo_steps": 10, "num_generations": 4}
OFFER = {"offer_id": 555, "gpu_name": "RTX 4090", "vram_gb": 24.0, "price_per_hour": 0.3, "on_demand_per_hour": 0.45,
         "reliability": 0.99, "perf_per_dollar": 200.0, "inet_down_mbps": 800, "where": "Poland, PL", "cuda": 13.0}


def scripts():
    return {
        "dean": [t("write_syllabus", SYL, done=True)],
        "examiner": [t("write_exam_generator", {"code": GEN_A}), t("write_grader", {"code": GRADE_A}, done=True)],
        "tutor": [t("write_train_generator", {"code": GEN_B}), t("write_reward", {"code": GRADE_B_AGREES}),
                  t("set_recipe", RECIPE, done=True)],
        "bursar": [t("market_search", {"interruptible": True}),
                   t("propose_rent", {"offer_id": 555, "gpu_name": "RTX 4090", "bid": 0.3, "interruptible": True,
                                      "price_per_hour": 0.3, "hours_est": 1.0, "reason": "cheapest reliable 4090"},
                     done=True)],
    }


class FakeCampus:
    name = "fake"

    def __init__(self):
        self.polls = 0

    async def launch(self, run_id, bundle, files, *, offer, bid, interruptible, resume):
        assert Path(files["sft.jsonl"]).exists() and "def reward" in bundle["grpo"]["reward_code"]
        return {"job_id": "j1", "instance_id": None}

    async def poll(self, job):
        self.polls += 1
        if self.polls == 1:
            return "running", [{"phase": "sft", "step": 10, "loss": 1.2}, {"phase": "sft", "step": 10, "loss": 1.2}]
        return "done", [{"phase": "grpo", "step": 10, "reward_mean": 0.9}]

    async def fetch_final(self, job, dest):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "adapter_model.safetensors").write_bytes(b"weights")
        return dest

    async def stop(self, job):
        pass


def solve(prompt):
    a, b = map(int, re.findall(r"\d+", prompt)[:2])
    return str(a + b)


class FakeEvaluator:
    async def complete(self, adapter, prompts, max_new_tokens):
        return [solve(p) if adapter else "I think 7" for p in prompts]


class FakeReference:
    async def complete(self, prompts):
        return [solve(p) if i % 2 else "nope" for i, p in enumerate(prompts)]

    def take_cost(self):
        return 0.01


async def auto_approve(school):
    while True:
        for p in school.queue.pending():
            school.queue.resolve(p["id"], approved=True, by="test")
        await asyncio.sleep(0.01)


async def test_full_flow(tmp_path):
    sc = scripts()
    school = School("r1", tmp_path, SchoolConfig(cap_usd=3.0, exam_n=50, probe_n=30, poll_s=0.01),
                    llm_for=lambda role: ScriptLLM(f"m-{role}", sc[role]), campus=FakeCampus(),
                    evaluator=FakeEvaluator(), reference=FakeReference(), policy_cfg=PolicyConfig(approval_timeout_s=5))

    async def fake_search(*a, **k):
        school.market = [OFFER]
        school.log.append("bursar", "market.snapshot", {"n": 1, "offers": [OFFER]})
        return {"offers": [OFFER]}

    school.market_search = fake_search
    approver = asyncio.create_task(auto_approve(school))
    try:
        receipt = await school.run("teach a model to add two numbers")
    finally:
        approver.cancel()
    assert receipt["scores"]["base"] == 0.0
    assert receipt["scores"]["graduate"] == 1.0
    assert receipt["scores"]["reference"] == pytest.approx(0.5, abs=0.05)
    assert "base+3shot" in receipt["scores"] and "reference+3shot" in receipt["scores"]
    kinds = [e.kind for e in school.log.events()]
    assert kinds.index("graduate.frozen") < max(i for i, e in enumerate(school.log.events())
                                                if e.kind == "exam.sat" and e.payload["who"] == "graduate")
    assert "approval.resolved" in kinds and kinds.count("train.metric") == 2
    de = next(e for e in school.log.events() if e.kind == "double_entry")
    assert de.payload["passed"]
    sealed = next(e for e in school.log.events() if e.kind == "exam.sealed").payload
    assert sealed["gold_pass_rate"] == 1.0 and sealed["shuffled_pass_rate"] < 0.2
    # no examiner-private content reaches other roles' context
    assert "write_exam_generator" not in school.context_for("tutor", n=500)
    assert "write_exam_generator" in school.context_for("examiner", n=500)


async def test_tutor_cannot_read_exam(tmp_path):
    sc = scripts()
    school = School("r2", tmp_path, SchoolConfig(exam_n=20, probe_n=20),
                    llm_for=lambda role: ScriptLLM(role, sc[role]), campus=FakeCampus(), evaluator=FakeEvaluator())
    school.exam.save_generator(GEN_A)
    (school.exam.root / "items.jsonl").write_text('{"prompt": "secret"}\n', encoding="utf-8")
    sneaky = ("def generate(n, seed):\n    data = open(%r).read()\n"
              "    return [{'prompt': data + str(i), 'answer': '1'} for i in range(n)]\n") % (
        (school.exam.root / "items.jsonl").as_posix())
    tool = school.registry.get("write_train_generator", "tutor")
    from hedgeschool.faculty.roles import CodeArgs
    res = tool.fn(CodeArgs(code=sneaky))
    assert res["accepted"] is False and "protected" in res["problem"]


class EvictingCampus(FakeCampus):
    """First machine gets evicted mid-lesson; the second finishes."""

    def __init__(self, school_ref):
        super().__init__()
        self.launches = []
        self.school_ref = school_ref

    async def launch(self, run_id, bundle, files, *, offer, bid, interruptible, resume):
        self.launches.append(resume)
        return {"job_id": f"j{len(self.launches)}", "instance_id": None}

    async def poll(self, job):
        self.polls += 1
        if job["job_id"] == "j1":
            if self.polls == 2:
                self.school_ref[0].evicted = True  # what the watchdog does on an outbid
            return "running", [{"phase": "sft", "step": 10 * self.polls, "loss": 1.0}]
        return "done", [{"phase": "grpo", "step": 10, "reward_mean": 0.9}]


async def test_eviction_relocates_and_resumes(tmp_path):
    sc = scripts()
    sc["bursar"] += [t("market_search", {"interruptible": True}),
                     t("propose_rent", {"offer_id": 555, "gpu_name": "RTX 4090", "bid": 0.3, "interruptible": True,
                                        "price_per_hour": 0.3, "hours_est": 1.0, "reason": "relocate"}, done=True)]
    ref = [None]
    campus = EvictingCampus(ref)
    school = School("r3", tmp_path, SchoolConfig(exam_n=40, probe_n=30, poll_s=0.01),
                    llm_for=lambda role: ScriptLLM(role, sc[role]), campus=campus, evaluator=FakeEvaluator(),
                    policy_cfg=PolicyConfig(approval_timeout_s=5))
    ref[0] = school

    async def fake_search(*a, **k):
        school.market = [OFFER]
        return {"offers": [OFFER]}

    school.market_search = fake_search
    approver = asyncio.create_task(auto_approve(school))
    try:
        receipt = await school.run("teach a model to add two numbers")
    finally:
        approver.cancel()
    assert campus.launches == [False, True]
    assert receipt["relocations"] == 1
    assert "lesson.evicted" in [e.kind for e in school.log.events()]
