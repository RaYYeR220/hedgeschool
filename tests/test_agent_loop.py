import json

import pytest
from pydantic import BaseModel

from hedgeschool.faculty.base import Agent, AgentStuck, Registry, Tool
from hedgeschool.ledger import Ledger
from hedgeschool.llm import Usage
from hedgeschool.log import RunLog
from hedgeschool.policy import ApprovalQueue, Policy, PolicyConfig


class FakeLLM:
    model = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.usage = Usage()

    async def chat(self, messages, **kw):
        self.usage.usd += 0.001
        r = self.replies.pop(0)
        return r if isinstance(r, str) else json.dumps(r)


class Echo(BaseModel):
    text: str


class Rent(BaseModel):
    offer_id: int
    bid: float = 0.3


def turn(tool=None, args=None, done=False):
    return {"thought": "t", "say": "s", "action": {"tool": tool, "args": args or {}} if tool else None, "done": done}


@pytest.fixture
def setup(tmp_path):
    log = RunLog(tmp_path / "log.jsonl", run_id="r")
    led = Ledger(log, cap_usd=3.0)
    reg = Registry()
    called = []
    reg.add(Tool("echo", "echo text", {"tutor"}, Echo, lambda a: called.append(a.text) or a.text.upper()))
    reg.add(Tool("propose_rent", "rent a GPU", {"bursar"}, Rent, lambda a: called.append(a.offer_id) or "rented",
                 risky=True, est_usd=lambda a: 0.5))

    def make(role, replies, timeout=0.05):
        q = ApprovalQueue(log, timeout_s=timeout)
        return Agent(role, "charter", FakeLLM(replies), reg, log, Policy(PolicyConfig()), q, led), q

    return make, log, called, led


async def test_valid_tool_call(setup):
    make, log, called, led = setup
    agent, _ = make("tutor", [turn("echo", {"text": "hi"}, done=True)])
    out = await agent.step("g", "ctx")
    assert out["done"] and out["result"] == "HI" and called == ["hi"]
    kinds = [e.kind for e in log.events()]
    assert "tool.call" in kinds and "tool.result" in kinds
    assert led.spent() == pytest.approx(0.001)


async def test_tool_outside_role_rejected(setup):
    make, log, called, _ = setup
    agent, _ = make("tutor", [turn("propose_rent", {"offer_id": 1})])
    out = await agent.step("g", "ctx")
    assert "rejected" in out and called == []


async def test_bad_args_rejected(setup):
    make, _, called, _ = setup
    agent, _ = make("tutor", [turn("echo", {"nope": 1})])
    assert "rejected" in await agent.step("g", "ctx")


async def test_three_bad_turns_pause(setup):
    make, log, _, _ = setup
    agent, _ = make("tutor", ["not json"] * 6)
    with pytest.raises(AgentStuck):
        for _ in range(3):
            await agent.step("g", "ctx")
    assert log.events()[-1].kind == "run.paused"


async def test_risky_denied_never_runs(setup):
    make, log, called, _ = setup
    agent, _ = make("bursar", [turn("propose_rent", {"offer_id": 7})])
    out = await agent.step("g", "ctx")  # nobody approves -> timeout -> denied
    assert "denied" in out and called == []
    assert "tool.denied" in [e.kind for e in log.events()]


async def test_risky_over_cap_blocked(setup):
    make, log, called, led = setup
    led.charge("vast", 2.8, {})
    agent, _ = make("bursar", [turn("propose_rent", {"offer_id": 7})])
    out = await agent.step("g", "ctx")
    assert "blocked" in out and called == []
    assert "approval.request" not in [e.kind for e in log.events()]


async def test_risky_approved_runs(setup):
    import asyncio

    make, log, called, _ = setup
    agent, q = make("bursar", [turn("propose_rent", {"offer_id": 9}, done=True)], timeout=5)
    task = asyncio.create_task(agent.step("g", "ctx"))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if q.pending():
            break
    q.resolve(q.pending()[0]["id"], approved=True, by="owner")
    out = await task
    assert out["result"] == "rented" and called == [9]
