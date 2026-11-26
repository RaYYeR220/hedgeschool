import asyncio

import pytest

from hedgeschool.ledger import Ledger
from hedgeschool.log import RunLog
from hedgeschool.policy import Action, ApprovalQueue, Policy, PolicyConfig


@pytest.fixture
def log(tmp_path):
    return RunLog(tmp_path / "log.jsonl", run_id="r1")


def test_ledger_charges_and_cap(log):
    led = Ledger(log, cap_usd=3.0)
    led.charge("vast", 1.25, {"instance": 1})
    led.charge("llm", 0.05, {})
    assert led.spent() == pytest.approx(1.30)
    assert not led.would_exceed(1.69)
    assert led.would_exceed(1.71)
    assert led.projected(dph=0.40, hours=1.5) == pytest.approx(0.60)
    kinds = [e.kind for e in log.events()]
    assert kinds == ["ledger.charge", "ledger.charge"]


def test_ledger_rebuilds_from_log(log, tmp_path):
    Ledger(log, cap_usd=3.0).charge("vast", 0.5, {})
    again = Ledger(RunLog(tmp_path / "log.jsonl", run_id="r1"), cap_usd=3.0)
    assert again.spent() == pytest.approx(0.5)


def test_rent_always_needs_approval(log):
    p, led = Policy(PolicyConfig()), Ledger(log, cap_usd=3.0)
    reason = p.needs_approval(Action(tool="propose_rent", args={"bid": 0.30, "interruptible": True}, actor="bursar"), led)
    assert reason and "rent" in reason


def test_high_bid_reason(log):
    p, led = Policy(PolicyConfig(bid_threshold=0.60)), Ledger(log, cap_usd=3.0)
    reason = p.needs_approval(Action(tool="propose_rent", args={"bid": 0.61, "interruptible": True}, actor="bursar"), led)
    assert "bid" in reason


def test_on_demand_reason(log):
    p, led = Policy(PolicyConfig()), Ledger(log, cap_usd=3.0)
    reason = p.needs_approval(Action(tool="propose_rent", args={"interruptible": False}, actor="bursar"), led)
    assert "on-demand" in reason


def test_publish_and_unsynced_destroy_need_approval(log):
    p, led = Policy(PolicyConfig()), Ledger(log, cap_usd=3.0)
    assert p.needs_approval(Action(tool="publish", args={}, actor="dean"), led)
    assert p.needs_approval(Action(tool="destroy", args={"unsynced_ckpt": True}, actor="bursar"), led)
    assert p.needs_approval(Action(tool="destroy", args={"unsynced_ckpt": False}, actor="bursar"), led) is None
    assert p.needs_approval(Action(tool="market_search", args={}, actor="bursar"), led) is None


def test_over_cap_is_hard_blocked(log):
    p, led = Policy(PolicyConfig()), Ledger(log, cap_usd=3.0)
    led.charge("vast", 2.9, {})
    assert p.hard_block(Action(tool="propose_rent", args={}, actor="bursar", est_usd=0.2), led)
    assert p.hard_block(Action(tool="propose_rent", args={}, actor="bursar", est_usd=0.05), led) is None


async def test_approval_resolves(log):
    q = ApprovalQueue(log, timeout_s=5)
    task = asyncio.create_task(q.request(Action(tool="publish", args={}, actor="dean"), "publish"))
    await asyncio.sleep(0.01)
    (pending,) = q.pending()
    q.resolve(pending["id"], approved=True, by="owner")
    assert await task is True
    kinds = [e.kind for e in log.events()]
    assert kinds == ["approval.request", "approval.resolved"]


async def test_approval_timeout_denies(log):
    q = ApprovalQueue(log, timeout_s=0.05)
    assert await q.request(Action(tool="publish", args={}, actor="dean"), "publish") is False
    assert log.events()[-1].kind == "approval.timeout"
    assert q.pending() == []
