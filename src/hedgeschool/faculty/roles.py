"""The four faculty members: their charters and the tools each one may use."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from ..skillcode import check_grader, generate
from .base import Registry, Tool

if TYPE_CHECKING:
    from ..school import School

DEAN = """You are the Dean of Hedgeschool. The school teaches one narrow skill to a small open model \
(the student, a 0.8B-parameter language model) on GPUs rented by the hour.
You turn the request into a syllabus that two colleagues implement independently, without ever talking \
to each other: the Examiner writes a hidden exam, the Tutor writes the training data. If your syllabus \
is ambiguous their graders disagree and the run stops. So:
- The skill must be checkable by a short Python function from the prompt text alone (no external data, \
no network, deterministic).
- State the exact input format (what every prompt contains), the exact output format (for example \
"reply with only the offer id"), and the decision rule that defines the single correct answer, with \
tie-breaks and edge cases spelled out.
- Every prompt is self-contained: everything needed to answer is inside it, and it ends with one sentence that
states the expected output format (for example "Reply with only the date as YYYY-MM-DD."), so an untrained
model is told exactly what to return.
- Answers are short (under 40 tokens) so a 0.8B model can learn them in under an hour.
- The answer must not be guessable: no single answer (like NONE, yes, or a common label) may be right for more than a fifth of the items, and the space of possible answers should be wide.
- The budget you set must not exceed the cap.
Call write_syllabus. If you are told the two graders disagree, call write_syllabus again with a sharper \
rule that resolves the listed mismatches. Then finish (done=true)."""

EXAMINER = """You are the Examiner of Hedgeschool. You alone write and hold the hidden exam; nobody \
else will see your items or your code. Implement the syllabus independently:
1. write_exam_generator(code): Python defining `generate(n: int, seed: int) -> list[dict]`, each dict \
{"prompt": str, "answer": str}. Standard library only; all randomness from random.Random(seed). Vary \
values widely, cover the syllabus edge cases, make about a fifth of the items hard.
2. write_grader(code): Python defining `grade(prompt: str, completion: str) -> float` in [0, 1]. Parse \
what you need from the prompt text and recompute the correct answer. Be lenient about surrounding \
whitespace, letter case and a trailing period; strict about the answer itself. If the output format asks \
for only the answer, judge the first non-empty line. No file or network access.
The school checks your code: the generator must be deterministic and varied, and your grader must give \
1.0 to your own answers. Fix and resubmit when a check fails; finish (done=true) once both pass."""

TUTOR = """You are the Tutor of Hedgeschool. You teach the student, a 0.8B-parameter model. You will never \
see the exam. Implement the syllabus independently:
1. write_train_generator(code): Python defining `generate(n: int, seed: int) -> list[dict]` with \
{"prompt": str, "answer": str}, standard library only, randomness from random.Random(seed). Make the \
prompts diverse (several phrasings, value ranges, orderings) so the student learns the rule and not the \
template, while keeping the exact input and output formats from the syllabus.
2. write_reward(code): Python defining `grade(prompt: str, completion: str) -> float` in [0, 1]. It is \
the reinforcement-learning reward and must give 1.0 to your own answers.
3. set_recipe: choose SFT and GRPO sizes. The lesson runs on a rented GPU where one SFT step (batch 8) takes \
about 0.3 s, so data is cheap and under-training is the usual failure. For a rule the student can \
pattern-match: 3000-5000 SFT rows and 600-1000 steps. For a skill that needs real computation (calendar or \
price arithmetic): 8000-15000 rows and 1500-2500 steps. lr 2e-4 for SFT. Then 80-200 GRPO steps with 8 \
generations at lr 5e-6 to fix the cases SFT still misses. max_completion_tokens just above the longest answer.
Fix and resubmit when a check fails; finish (done=true) once the generator, reward and recipe are set. \
During training you may be asked to read_metrics and decide whether to stop_training."""

BURSAR = """You are the Bursar of Hedgeschool. You buy GPU time on the Vast.ai marketplace for the lesson \
and answer for every cent. The student is small (0.8B); any GPU with at least 16 GB of VRAM and CUDA 12.8+ \
can teach it, as long as it is Ampere or newer (bf16) and outside mainland China (the model downloads come from the Hugging Face Hub); the search already filters both. Prefer interruptible (bid) instances: they cost a fraction of on-demand, and if the lesson \
is outbid it resumes from its last checkpoint on another machine. Weigh price, reliability (0.95+), the \
Vast performance-per-dollar score and network speed (the model downloads take a while on slow links). \
Estimate the cost as price x hours, including about 15 minutes of setup. When two offers are close, you may bench_offers first: it times a real training step on each, so you can compare dollars per step instead of trusting the listed performance score. Every rental needs the human's \
sign-off: give a one-line reason with the expected total. Never plan beyond the remaining budget. When \
you are told the lesson was evicted, search again and rent a new machine to resume. Finish (done=true) \
once a machine is rented."""


class SyllabusArgs(BaseModel):
    skill_name: str = Field(description="short-kebab-case")
    summary: str
    input_format: str
    output_format: str
    decision_rule: str
    examples: list[dict[str, str]] = Field(description="2-4 items {prompt, answer}")
    success_bar: str
    budget_usd: float


class CodeArgs(BaseModel):
    code: str


class RecipeArgs(BaseModel):
    sft_rows: int = Field(ge=200, le=20000)
    sft_steps: int = Field(ge=0, le=3000)
    sft_lr: float = Field(default=2e-4, gt=0, le=1e-3)
    grpo_steps: int = Field(ge=0, le=400)
    num_generations: int = Field(default=4, ge=2, le=16)
    grpo_lr: float = Field(default=5e-6, gt=0, le=1e-4)
    max_completion_tokens: int = Field(default=64, ge=8, le=512)
    lora_r: int = Field(default=16, ge=4, le=128)


class NoArgs(BaseModel):
    pass


class StopArgs(BaseModel):
    reason: str


class SearchArgs(BaseModel):
    gpu_names: list[str] | None = None
    max_dph: float | None = None
    min_vram_gb: float = 16
    interruptible: bool = True
    limit: int = Field(default=12, ge=1, le=30)


class BenchArgs(BaseModel):
    offer_ids: list[int] = Field(min_length=1, max_length=2)
    interruptible: bool = True
    reason: str


class RentArgs(BaseModel):
    offer_id: int
    gpu_name: str
    bid: float | None = Field(default=None, description="$/h bid for interruptible; null for on-demand")
    interruptible: bool = True
    price_per_hour: float
    hours_est: float = Field(gt=0, le=6)
    reason: str


def _rent_estimate(a: BaseModel) -> float:
    return float(a.price_per_hour) * float(a.hours_est)  # type: ignore[attr-defined]


def build_registry(school: "School") -> Registry:
    reg = Registry()

    # Dean
    def write_syllabus(a: SyllabusArgs) -> dict[str, Any]:
        if a.budget_usd > school.ledger.cap_usd:
            raise ValueError(f"budget ${a.budget_usd} is over the ${school.ledger.cap_usd} cap")
        school.state["syllabus"] = a.model_dump()
        school.log.append("dean", "syllabus", a.model_dump())
        return {"saved": True, "revision": school.bump("syllabus_rev")}

    reg.add(Tool("write_syllabus", "set or replace the syllabus", {"dean"}, SyllabusArgs, write_syllabus))

    # Examiner (everything it sees stays private to it)
    def write_exam_generator(a: CodeArgs) -> dict[str, Any]:
        chk = generate(a.code, 200, school.exam.probe_seed, school.exam.workdir)
        if not chk.ok:
            return {"accepted": False, "problem": chk.problem}
        school.exam.save_generator(a.code)
        school.exam.clear_grader()  # a new generator must be re-checked against the grader
        return {"accepted": True, "preview": chk.preview, "private": "examiner",
                "note": "submit (or resubmit) the grader next"}

    def write_grader(a: CodeArgs) -> dict[str, Any]:
        gen = school.exam.generator()
        if not gen:
            return {"accepted": False, "problem": "write the exam generator first"}
        items = generate(gen, 200, school.exam.probe_seed + 1, school.exam.workdir).items
        chk = check_grader(a.code, items, school.exam.workdir)
        if not chk.ok:
            return {"accepted": False, "problem": chk.problem, "example": chk.preview, "private": "examiner"}
        school.exam.save_grader(a.code)
        return {"accepted": True, "private": "examiner"}

    reg.add(Tool("write_exam_generator", "submit the exam generator code", {"examiner"}, CodeArgs, write_exam_generator))
    reg.add(Tool("write_grader", "submit the exam grader code", {"examiner"}, CodeArgs, write_grader))

    # Tutor (sandboxed with the exam directory unreadable)
    def write_train_generator(a: CodeArgs) -> dict[str, Any]:
        chk = generate(a.code, 200, 7, school.tutor_dir, deny=[school.exam.root])
        if not chk.ok:
            return {"accepted": False, "problem": chk.problem}
        school.state["train_generator"] = a.code
        school.state.pop("reward", None)  # the reward must be re-checked against the new generator
        return {"accepted": True, "preview": chk.preview, "note": "submit (or resubmit) the reward next"}

    def write_reward(a: CodeArgs) -> dict[str, Any]:
        gen = school.state.get("train_generator")
        if not gen:
            return {"accepted": False, "problem": "write the training generator first"}
        items = generate(gen, 200, 8, school.tutor_dir, deny=[school.exam.root]).items
        chk = check_grader(a.code, items, school.tutor_dir, deny=[school.exam.root])
        if not chk.ok:
            return {"accepted": False, "problem": chk.problem, "example": chk.preview}
        school.state["reward"] = a.code
        return {"accepted": True}

    def set_recipe(a: RecipeArgs) -> dict[str, Any]:
        school.state["recipe"] = a.model_dump()
        school.log.append("tutor", "recipe", a.model_dump())
        return {"saved": True}

    def read_metrics(_: NoArgs) -> dict[str, Any]:
        return school.metrics_summary()

    def stop_training(a: StopArgs) -> dict[str, Any]:
        school.state["stop_requested"] = a.reason
        return {"stopping": True}

    reg.add(Tool("write_train_generator", "submit the training data generator", {"tutor"}, CodeArgs, write_train_generator))
    reg.add(Tool("write_reward", "submit the reward / grading function", {"tutor"}, CodeArgs, write_reward))
    reg.add(Tool("set_recipe", "choose SFT/GRPO sizes", {"tutor"}, RecipeArgs, set_recipe))
    reg.add(Tool("read_metrics", "latest training metrics", {"tutor"}, NoArgs, read_metrics))
    reg.add(Tool("stop_training", "stop the lesson early", {"tutor"}, StopArgs, stop_training))

    # Bursar
    async def market_search(a: SearchArgs) -> dict[str, Any]:
        return await school.market_search(a.gpu_names, a.max_dph, a.min_vram_gb, a.interruptible, a.limit)

    async def propose_rent(a: RentArgs) -> dict[str, Any]:
        return await school.rent(a)

    async def bench_offers(a: BenchArgs) -> dict[str, Any]:
        return await school.bench_offers(a.offer_ids, a.interruptible)

    def _bench_estimate(a: BaseModel) -> float:
        rows = [o for o in school.market if o["offer_id"] in a.offer_ids]  # type: ignore[attr-defined]
        return sum(o["price_per_hour"] for o in rows) * 0.25

    reg.add(Tool("market_search", "search live Vast offers", {"bursar"}, SearchArgs, market_search))
    reg.add(Tool("bench_offers", "rent 1-2 offers for ~10 minutes to time a real training step on each "
                 "(returns measured seconds per step and dollars per 1000 steps)", {"bursar"}, BenchArgs, bench_offers,
                 risky=True, est_usd=_bench_estimate))
    reg.add(Tool("propose_rent", "rent a machine for the lesson", {"bursar"}, RentArgs, propose_rent,
                 risky=True, est_usd=_rent_estimate))
    return reg


CHARTERS = {"dean": DEAN, "examiner": EXAMINER, "tutor": TUTOR, "bursar": BURSAR}
