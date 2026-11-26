"""The Examiner's sealed drawer.

Exam code and items live in a directory that every other sandboxed process is
forbidden to read. The exam seed is drawn from the OS at sealing time and is
never shown to any agent.
"""

from __future__ import annotations

import hashlib
import json
import random
import secrets
from pathlib import Path

from .skillcode import derangement, generate, grade_many


class ExamStore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.workdir = self.root / "work"
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.probe_seed = 1_000 + secrets.randbelow(1_000_000)

    def _write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def _read(self, name: str) -> str | None:
        p = self.root / name
        return p.read_text(encoding="utf-8") if p.exists() else None

    def save_generator(self, code: str) -> None:
        self._write("generator.py", code)

    def save_grader(self, code: str) -> None:
        self._write("grader.py", code)

    def clear_grader(self) -> None:
        (self.root / "grader.py").unlink(missing_ok=True)

    def generator(self) -> str | None:
        return self._read("generator.py")

    def grader(self) -> str | None:
        return self._read("grader.py")

    def seal(self, n: int) -> dict:
        """Draw the hidden exam with a fresh secret seed and run its controls."""
        gen, grader = self.generator(), self.grader()
        assert gen and grader, "exam code missing"
        seed = secrets.randbits(31)
        chk = generate(gen, n, seed, self.workdir, timeout_s=120)
        if not chk.ok:
            raise RuntimeError(f"exam generation failed: {chk.problem}")
        items = [{"id": f"q{i:03d}", **it} for i, it in enumerate(chk.items)]
        lines = "\n".join(json.dumps(x, ensure_ascii=False) for x in items) + "\n"
        self._write("items.jsonl", lines)
        digest = hashlib.sha256(lines.encode()).hexdigest()
        # positive control: the gold answers must pass; negative control: shuffled answers must not
        gold, _ = grade_many(grader, [(x["prompt"], x["answer"]) for x in items], self.workdir)
        perm = derangement(len(items), random.Random(seed))
        shuffled, _ = grade_many(grader, [(x["prompt"], items[j]["answer"]) for x, j in zip(items, perm)],
                                 self.workdir)
        top_answer = max(set(x["answer"] for x in items), key=lambda a: sum(x["answer"] == a for x in items))
        always_top, _ = grade_many(grader, [(x["prompt"], top_answer) for x in items], self.workdir)
        controls = {
            "gold_pass_rate": round(sum(v or 0 for v in gold) / len(items), 4),
            "always_most_common_rate": round(sum(v or 0 for v in always_top) / len(items), 4),
            "shuffled_pass_rate": round(sum(v or 0 for v in shuffled) / len(items), 4),
        }
        self._write("seal.json", json.dumps({"seed": seed, "sha256": digest, "n": n, **controls}))
        return {"n": n, "sha256": digest, **controls}

    def items(self) -> list[dict]:
        text = self._read("items.jsonl") or ""
        return [json.loads(x) for x in text.splitlines() if x.strip()]

    def seal_info(self) -> dict:
        return json.loads(self._read("seal.json") or "{}")
