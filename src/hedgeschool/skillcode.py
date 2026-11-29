"""Checks on the code the faculty writes for a skill.

Contract (both the Examiner and the Tutor write their own, independently):

    def generate(n: int, seed: int) -> list[dict]:   # each {"prompt": str, "answer": str}
    def grade(prompt: str, completion: str) -> float: # 0.0..1.0, from the prompt text and completion only

`double_entry` runs both graders over the same (prompt, completion) pairs built
from both generators. Two independently written graders that disagree mean the
syllabus is ambiguous, and training against it would teach the wrong thing.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .sandbox import run_py


FORMAT_HINT = re.compile(r"\b(reply|answer|respond|output|return|give|write|state)\b", re.I)


class CodeCheck(BaseModel):
    ok: bool
    problem: str | None = None
    preview: list[dict[str, Any]] = []
    items: list[dict[str, str]] = []


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def generate(code: str, n: int, seed: int, workdir: Path, deny: list[Path] | None = None,
             timeout_s: float = 60, max_answer_share: float = 0.2) -> CodeCheck:
    r = run_py(code, "generate", {"n": n, "seed": seed}, workdir=workdir, deny_read=deny, timeout_s=timeout_s)
    if not r.ok:
        return CodeCheck(ok=False, problem=f"generate() failed: {r.error}")
    items = r.value
    if not isinstance(items, list) or len(items) != n:
        return CodeCheck(ok=False, problem=f"generate() must return a list of {n} items, got {type(items).__name__}"
                         f" of length {len(items) if isinstance(items, list) else '?'}")
    clean = []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not isinstance(it.get("prompt"), str) or not isinstance(it.get("answer"), str):
            return CodeCheck(ok=False, problem=f"item {i} must be {{'prompt': str, 'answer': str}}, got {str(it)[:200]}")
        if not it["prompt"].strip() or not it["answer"].strip():
            return CodeCheck(ok=False, problem=f"item {i} has an empty prompt or answer")
        clean.append({"prompt": it["prompt"], "answer": it["answer"]})
    bad_tail = [i for i, x in enumerate(clean) if not FORMAT_HINT.search(x["prompt"].strip().splitlines()[-1])]
    if bad_tail:
        i = bad_tail[0]
        return CodeCheck(ok=False, problem=(
            f"{len(bad_tail)}/{n} prompts do not end with a line telling the model how to answer (item {i} ends with "
            f"{clean[i]['prompt'].strip().splitlines()[-1][:120]!r}). End every prompt with a sentence such as "
            "'Reply with only the offer id, or NONE.' so an untrained model knows the expected format."))
    distinct = len({normalize(x["prompt"]) for x in clean})
    if n >= 20 and distinct < 0.9 * n:
        return CodeCheck(ok=False, problem=f"only {distinct}/{n} distinct prompts; the generator needs more variety")
    if n >= 40:
        top, count = Counter(normalize(x["answer"]) for x in clean).most_common(1)[0]
        if count / n > max_answer_share:
            return CodeCheck(ok=False, problem=f"the answer '{top}' is correct for {count}/{n} items ({count / n:.0%}); "
                             f"a model that always says it would score that much. Rebalance so no single answer "
                             f"covers more than {max_answer_share:.0%} of items.")
    # the same (n, seed) must give the same items; n may legitimately shape the draw (e.g. answer quotas)
    again = run_py(code, "generate", {"n": n, "seed": seed}, workdir=workdir, deny_read=deny, timeout_s=timeout_s)
    if not again.ok or [x.get("prompt") for x in again.value] != [x["prompt"] for x in clean]:
        return CodeCheck(ok=False, problem="generate(n, seed) returned different items when called twice with the "
                         "same n and seed; derive every random choice from random.Random(seed), and never from "
                         "time, id(), set or dict ordering of unhashable/unsorted data")
    return CodeCheck(ok=True, preview=clean[:3], items=clean)


def grade_many(code: str, pairs: list[tuple[str, str]], workdir: Path, deny: list[Path] | None = None,
               timeout_s: float = 120) -> tuple[list[float | None], str | None]:
    calls = [{"prompt": p, "completion": c} for p, c in pairs]
    r = run_py(code, "grade", {}, map_over=calls, workdir=workdir, deny_read=deny, timeout_s=timeout_s)
    if not r.ok:
        return [], f"grade() failed: {r.error}"
    vals: list[float | None] = []
    for v in r.value:
        try:
            vals.append(None if v is None else max(0.0, min(1.0, float(v))))
        except (TypeError, ValueError):
            vals.append(None)
    err = r.first_item_error if r.item_errors else None
    return vals, err


def corrupt(answer: str, rng: random.Random) -> str:
    a = answer.strip()
    if re.fullmatch(r"-?\d+", a):
        return str(int(a) + rng.choice([-1, 1, 7]))
    if len(a) > 1 and rng.random() < 0.5:
        return a[:-1]
    return a + rng.choice(["x", "0", " extra"])


def check_grader(code: str, items: list[dict[str, str]], workdir: Path, deny: list[Path] | None = None) -> CodeCheck:
    """A grader must give its own generator's answers full marks."""
    vals, err = grade_many(code, [(x["prompt"], x["answer"]) for x in items], workdir, deny)
    if err and not vals:
        return CodeCheck(ok=False, problem=err)
    bad = [i for i, v in enumerate(vals) if v is None or v < 0.999]
    if bad:
        i = bad[0]
        return CodeCheck(ok=False, problem=f"grade() gave {vals[i]} to the generator's own answer on item {i} "
                         f"({len(bad)}/{len(items)} such items); first error: {err}",
                         preview=[{**items[i], "score": vals[i]}])
    return CodeCheck(ok=True)


class DoubleEntry(BaseModel):
    agreement: float
    n_pairs: int
    examiner_self: float
    tutor_self: float
    tutor_on_examiner_answers: float
    examiner_on_tutor_answers: float
    mismatches_examiner_side: list[dict[str, Any]]
    mismatches_tutor_side: list[dict[str, Any]]
    bad_answers_examiner_side: list[dict[str, Any]] = []
    bad_answers_tutor_side: list[dict[str, Any]] = []

    def ambiguous(self, bar: float = 0.98) -> bool:
        """The graders disagree with each other: the syllabus leaves room for two readings."""
        return self.agreement < bar

    def bad_generator(self, bar: float = 0.98) -> str | None:
        """Graders agree, but one side's generator writes answers that fail its own rule."""
        if self.examiner_self < 0.999 or self.tutor_on_examiner_answers < bar:
            return "examiner"
        if self.tutor_self < 0.999 or self.examiner_on_tutor_answers < bar:
            return "tutor"
        return None

    def passed(self, bar: float = 0.98) -> bool:
        return self.agreement >= bar and self.tutor_on_examiner_answers >= bar and self.examiner_on_tutor_answers >= bar


def _mean(xs: list[float | None]) -> float:
    return sum(x or 0.0 for x in xs) / max(1, len(xs))


def double_entry(examiner_items: list[dict[str, str]], examiner_grader: str,
                 tutor_items: list[dict[str, str]], tutor_grader: str,
                 workdir: Path, seed: int = 0) -> DoubleEntry:
    rng = random.Random(seed)
    pairs: list[tuple[str, str]] = []
    origin: list[str] = []
    for side, items in (("examiner", examiner_items), ("tutor", tutor_items)):
        for i, it in enumerate(items):
            other = items[(i + 1) % len(items)]["answer"]
            for comp in (it["answer"], corrupt(it["answer"], rng), other):
                pairs.append((it["prompt"], comp))
                origin.append(side)
    se, err_e = grade_many(examiner_grader, pairs, workdir)
    st, err_t = grade_many(tutor_grader, pairs, workdir)
    if not se or not st:
        raise RuntimeError(err_e or err_t or "grader produced no scores")
    agree = [a is not None and b is not None and abs(a - b) < 0.01 for a, b in zip(se, st)]
    gold_idx = list(range(0, len(pairs), 3))
    e_gold = [i for i in gold_idx if origin[i] == "examiner"]
    t_gold = [i for i in gold_idx if origin[i] == "tutor"]
    mism = [i for i, ok in enumerate(agree) if not ok]

    def ex(i: int) -> dict[str, Any]:
        return {"prompt": pairs[i][0][:400], "completion": pairs[i][1][:120], "examiner": se[i], "tutor": st[i]}

    def bad(idx: list[int]) -> list[dict[str, Any]]:
        return [{"prompt": pairs[i][0][:500], "your_answer": pairs[i][1][:120], "examiner_grade": se[i],
                 "tutor_grade": st[i]} for i in idx if (se[i] or 0) < 0.999 or (st[i] or 0) < 0.999][:4]

    return DoubleEntry(
        bad_answers_examiner_side=bad(e_gold),
        bad_answers_tutor_side=bad(t_gold),
        agreement=round(sum(agree) / len(agree), 4),
        n_pairs=len(pairs),
        examiner_self=round(_mean([se[i] for i in e_gold]), 4),
        tutor_self=round(_mean([st[i] for i in t_gold]), 4),
        tutor_on_examiner_answers=round(_mean([st[i] for i in e_gold]), 4),
        examiner_on_tutor_answers=round(_mean([se[i] for i in t_gold]), 4),
        mismatches_examiner_side=[ex(i) for i in mism if origin[i] == "examiner"][:4],
        mismatches_tutor_side=[ex(i) for i in mism if origin[i] == "tutor"][:4],
    )


def derangement(n: int, rng: random.Random) -> list[int]:
    if n < 2:
        return list(range(n))
    while True:
        p = list(range(n))
        rng.shuffle(p)
        if all(i != j for i, j in enumerate(p)):
            return p
