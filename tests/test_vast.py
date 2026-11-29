import json
from pathlib import Path

import httpx
import pytest
import respx

from hedgeschool.ledger import Ledger
from hedgeschool.log import RunLog
from hedgeschool.vast import Offer, search_offers
from hedgeschool.vast.watchdog import Watchdog

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "bundles.json").read_text(encoding="utf-8"))


def test_offer_parsing_from_real_snapshot():
    offers = [Offer.from_api(o) for o in FIXTURE["offers"]]
    assert len(offers) == 64
    o = offers[0]
    assert o.gpu_ram_gb == pytest.approx(24.0)
    assert o.dph > 0 and o.verified and o.cpu_arch == "amd64"
    assert all(x.dph <= y.dph for x, y in zip(offers, offers[1:]))


@respx.mock
async def test_search_backs_off_on_429():
    route = respx.get("https://console.vast.ai/api/v0/bundles/").mock(
        side_effect=[httpx.Response(429), httpx.Response(429), httpx.Response(429), httpx.Response(200, json=FIXTURE)]
    )
    offers = await search_offers(base_delay=0.001)
    assert route.call_count == 4
    assert len(offers) == 64


class FakeClient:
    def __init__(self):
        self.status: dict[int, str] = {}
        self.destroyed: list[int] = []

    async def show(self, iid):
        return {"actual_status": self.status[iid], "dph_total": 0.36}

    async def destroy(self, iid):
        self.destroyed.append(iid)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    log = RunLog(tmp_path / "log.jsonl", run_id="r")
    clock, client = Clock(), FakeClient()
    led = Ledger(log, cap_usd=3.0)
    wd = Watchdog(client, led, log, idle_s=600, stuck_s=360, clock=clock)
    return wd, client, clock, led, log


async def test_charges_running_time(env):
    wd, client, clock, led, _ = env
    client.status[1] = "running"
    wd.track(1, dph=0.36, interruptible=True, role="train")
    for _ in range(10):
        clock.t += 60
        wd.note_activity(1)
        await wd.tick()
    # first tick moves created->running and charges the startup minute too
    assert led.spent() == pytest.approx(0.36 * 600 / 3600)


async def test_stuck_instance_destroyed(env):
    wd, client, clock, _, log = env
    client.status[2] = "exited"
    wd.track(2, dph=0.36, interruptible=False, role="train")
    clock.t += 30
    await wd.tick()
    assert client.destroyed == []
    clock.t += 400
    await wd.tick()
    assert client.destroyed == [2]
    assert log.events()[-1].payload["reason"].startswith("stuck")


async def test_idle_instance_destroyed(env):
    wd, client, clock, _, _ = env
    client.status[3] = "running"
    wd.track(3, dph=0.36, interruptible=True, role="train")
    clock.t += 10
    await wd.tick()
    clock.t += 700
    await wd.tick()
    assert client.destroyed == [3]


async def test_eviction_reported(env):
    wd, client, clock, _, log = env
    seen = []
    wd.on_evicted = lambda t: seen.append(t.id)
    client.status[4] = "running"
    wd.track(4, dph=0.36, interruptible=True, role="train")
    clock.t += 20
    wd.note_activity(4)
    await wd.tick()
    client.status[4] = "exited"
    clock.t += 20
    await wd.tick()
    assert seen == [4] and client.destroyed == [4]
    assert "instance.evicted" in [e.kind for e in log.events()]


async def test_cap_breach_destroys_everything(env):
    wd, client, clock, led, _ = env
    client.status[5] = client.status[6] = "running"
    wd.track(5, dph=0.36, interruptible=True, role="train")
    wd.track(6, dph=0.36, interruptible=True, role="bench")
    led.charge("llm", 2.999, {})
    clock.t += 60
    wd.note_activity(5)
    wd.note_activity(6)
    await wd.tick()
    assert sorted(client.destroyed) == [5, 6]


async def test_destroying_a_gone_instance_is_fine(env):
    wd, client, clock, _, log = env

    async def gone(iid):
        raise RuntimeError('HTTP 404 {"error": "no_such_instance"}')

    client.destroy = gone
    client.status[9] = "running"
    wd.track(9, dph=0.36, interruptible=True, role="lesson")
    await wd.destroy_all("lesson finished")
    assert 9 not in wd.tracked
