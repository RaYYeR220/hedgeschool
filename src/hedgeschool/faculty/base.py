"""The loop every faculty member runs: read the shared log, think, act through a tool.

An agent can only call tools granted to its role. Risky tools pass the policy
(hard budget block, then human approval) before their code runs. Malformed
turns are handed back once for repair; three bad turns in a row pause the run
for a person instead of letting the agent flail.
"""

from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from ..ledger import Ledger
from ..llm import parse_json
from ..log import RunLog
from ..policy import Action, ApprovalQueue, Policy

TURN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "thought": {"type": "string"},
        "say": {"type": ["string", "null"]},
        "action": {
            "type": ["object", "null"],
            "properties": {"tool": {"type": "string"}, "args": {"type": "object"}},
            "required": ["tool", "args"],
        },
        "done": {"type": "boolean"},
    },
    "required": ["thought", "action", "done"],
}


@dataclass
class Tool:
    name: str
    description: str
    roles: set[str]
    args_model: type[BaseModel]
    fn: Callable[..., Any]
    risky: bool = False
    est_usd: Callable[[BaseModel], float] | None = None

    def signature(self) -> str:
        props = self.args_model.model_json_schema().get("properties", {})
        args = ", ".join(f"{k}: {v.get('type', 'any')}" for k, v in props.items())
        flag = " [needs sign-off]" if self.risky else ""
        return f"- {self.name}({args}){flag}: {self.description}"


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def add(self, tool: Tool) -> Tool:
        self.tools[tool.name] = tool
        return tool

    def for_role(self, role: str) -> list[Tool]:
        return [t for t in self.tools.values() if role in t.roles]

    def get(self, name: str, role: str) -> Tool | None:
        t = self.tools.get(name)
        return t if t and role in t.roles else None


class AgentStuck(RuntimeError):
    pass


def _short(value: Any, limit: int = 1500) -> Any:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more chars]"


@dataclass
class Agent:
    role: str
    charter: str
    llm: Any
    registry: Registry
    log: RunLog
    policy: Policy
    queue: ApprovalQueue
    ledger: Ledger
    max_history: int = 10
    private: bool = False
    history: list[dict[str, str]] = field(default_factory=list)
    rejections: int = 0

    def _log(self, actor: str, kind: str, payload: dict[str, Any]) -> None:
        if self.private:
            payload = {**payload, "private": self.role}
        self.log.append(actor, kind, payload)

    def system_prompt(self) -> str:
        tools = "\n".join(t.signature() for t in self.registry.for_role(self.role))
        return (
            f"{self.charter}\n\nYou act only through these tools:\n{tools}\n\n"
            "Reply with ONE JSON object and nothing else: "
            '{"thought": "<private reasoning, brief>", "say": "<one line for the shared log, or null>", '
            '"action": {"tool": "<name>", "args": {...}} or null, "done": true|false}. '
            "Set done=true only when your part of the current phase is complete."
        )

    async def _ask(self, goal: str, context: str) -> dict[str, Any]:
        msgs = [{"role": "system", "content": self.system_prompt()}, *self.history[-self.max_history:],
                {"role": "user", "content": f"GOAL: {goal}\n\nSHARED LOG (latest):\n{context}"}]
        before = self.llm.usage.usd
        try:
            text = await self.llm.chat(msgs, schema=TURN_SCHEMA)
        except Exception as exc:
            if "context" not in str(exc).lower() or len(self.history) < 2:
                raise
            # the conversation outgrew the model's window: keep the newest half and try again
            self.history = self.history[len(self.history) // 2:]
            msgs = [msgs[0], *self.history, msgs[-1]]
            text = await self.llm.chat(msgs, schema=TURN_SCHEMA)
        try:
            turn = parse_json(text)
        except Exception as exc:
            msgs += [{"role": "assistant", "content": text[:2000]},
                     {"role": "user", "content": f"That was not one valid JSON object ({exc}). Reply again with only the JSON object."}]
            text = await self.llm.chat(msgs, schema=TURN_SCHEMA)
            turn = parse_json(text)  # second failure propagates to step()
        finally:
            self.ledger.charge("llm", self.llm.usage.usd - before, {"role": self.role, "model": self.llm.model})
        self.history += [{"role": "user", "content": f"GOAL: {goal}\n\nSHARED LOG (latest):\n{context}"},
                         {"role": "assistant", "content": json.dumps(turn, ensure_ascii=False)[:3000]}]
        return turn

    def _feedback(self, text: str) -> None:
        self.history.append({"role": "user", "content": f"RESULT: {text}"})

    def _reject(self, reason: str, raw: Any = None) -> dict[str, Any]:
        self.rejections += 1
        self._log(self.role, "action.rejected", {"reason": reason, "raw": _short(raw, 600) if raw else None})
        self._feedback(f"rejected: {reason}")
        if self.rejections >= 3:
            self.log.append(self.role, "run.paused", {"reason": f"{self.role} produced 3 unusable turns in a row"})
            raise AgentStuck(self.role)
        return {"done": False, "rejected": reason}

    async def step(self, goal: str, context: str) -> dict[str, Any]:
        try:
            turn = await self._ask(goal, context)
        except AgentStuck:
            raise
        except Exception as exc:
            return self._reject(f"unreadable reply: {exc}")
        self._log(self.role, "agent.turn", {"thought": _short(turn.get("thought", ""), 800),
                                                  "say": turn.get("say"), "done": bool(turn.get("done"))})
        action = turn.get("action")
        if not action:
            self.rejections = 0
            return {"done": bool(turn.get("done")), "say": turn.get("say")}
        name, args = action.get("tool"), action.get("args") or {}
        tool = self.registry.get(name, self.role)
        if tool is None:
            return self._reject(f"tool '{name}' is not available to the {self.role}", action)
        try:
            parsed = tool.args_model.model_validate(args)
        except ValidationError as exc:
            return self._reject(f"bad arguments for {name}: {exc.errors()[:3]}", action)
        self.rejections = 0
        est = tool.est_usd(parsed) if tool.est_usd else 0.0
        act = Action(tool=name, args=parsed.model_dump(), actor=self.role, est_usd=est)
        self._log(self.role, "tool.call", {"tool": name, "args": _short(act.args, 1200), "est_usd": round(est, 4)})
        if tool.risky:
            if block := self.policy.hard_block(act, self.ledger):
                self.log.append("policy", "tool.blocked", {"tool": name, "reason": block})
                self._feedback(f"{name} blocked by policy: {block}")
                return {"done": False, "blocked": block}
            if reason := self.policy.needs_approval(act, self.ledger):
                if not await self.queue.request(act, reason):
                    self.log.append("policy", "tool.denied", {"tool": name, "reason": reason})
                    self._feedback(f"{name} was NOT approved by the human ({reason}). Choose another way.")
                    return {"done": False, "denied": reason}
        try:
            res = tool.fn(parsed)
            if inspect.isawaitable(res):
                res = await res
        except Exception as exc:
            self._log(self.role, "tool.error", {"tool": name, "error": _short(repr(exc), 800)})
            self._feedback(f"{name} failed: {exc!r}"[:1500])
            return {"done": False, "error": repr(exc)}
        self._log(self.role, "tool.result", {"tool": name, "result": _short(res, 1500)})
        self._feedback(f"{name} -> {_short(res, 2500)}")
        return {"done": bool(turn.get("done")), "tool": name, "result": res, "say": turn.get("say")}

    async def run_until_done(self, goal: str, context_fn: Callable[[], str] | Callable[[], Awaitable[str]],
                             max_steps: int = 14, check: Callable[[], str | None] | None = None) -> dict[str, Any]:
        """Step until the agent says it is done and `check` (if given) agrees nothing is missing."""
        last: dict[str, Any] = {}
        for _ in range(max_steps):
            ctx = context_fn()
            if inspect.isawaitable(ctx):
                ctx = await ctx
            last = await self.step(goal, ctx)
            if last.get("done"):
                missing = check() if check else None
                if not missing:
                    return last
                self._log(self.role, "agent.not_done", {"missing": missing})
                self._feedback(f"Not done yet: {missing}")
        self._log(self.role, "agent.step_limit", {"max_steps": max_steps})
        return last
