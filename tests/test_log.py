import json

from hedgeschool.log import GENESIS, RunLog, load_events, verify_chain


def make_log(tmp_path, n=5):
    log = RunLog(tmp_path / "log.jsonl", run_id="r1")
    for i in range(n):
        log.append("dean", "note", {"i": i})
    return log


def test_chain_roundtrip(tmp_path):
    log = make_log(tmp_path)
    events = load_events(tmp_path / "log.jsonl")
    assert len(events) == 5
    assert events[0].prev == GENESIS
    assert [e.seq for e in events] == [0, 1, 2, 3, 4]
    assert verify_chain(events) == (True, None)
    assert log.head() == events[-1].hash


def test_reopen_continues_chain(tmp_path):
    make_log(tmp_path, 3)
    log = RunLog(tmp_path / "log.jsonl", run_id="r1")
    e = log.append("bursar", "note", {})
    assert e.seq == 3
    assert verify_chain(load_events(tmp_path / "log.jsonl")) == (True, None)


def _rewrite(path, lines):
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def test_tamper_payload(tmp_path):
    make_log(tmp_path)
    path = tmp_path / "log.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    rows[2]["payload"]["i"] = 99
    _rewrite(path, rows)
    assert verify_chain(load_events(path)) == (False, 2)


def test_drop_event(tmp_path):
    make_log(tmp_path)
    path = tmp_path / "log.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    del rows[1]
    _rewrite(path, rows)
    assert verify_chain(load_events(path)) == (False, 1)


def test_reorder(tmp_path):
    make_log(tmp_path)
    path = tmp_path / "log.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    rows[3], rows[4] = rows[4], rows[3]
    _rewrite(path, rows)
    assert verify_chain(load_events(path)) == (False, 3)


async def test_subscribe_receives_new_events(tmp_path):
    log = RunLog(tmp_path / "log.jsonl", run_id="r1")
    log.append("dean", "note", {"i": 0})
    stream = log.subscribe(from_seq=0)
    first = await anext(stream)
    assert first.seq == 0
    log.append("dean", "note", {"i": 1})
    second = await anext(stream)
    assert second.seq == 1


def test_byte_level_verify_matches(tmp_path):
    from hedgeschool.log import verify_lines

    log = RunLog(tmp_path / "log.jsonl", run_id="r1")
    log.append("ledger", "ledger.charge", {"usd": 1e-05, "total": 2.0, "note": "é ✓"})
    log.append("dean", "note", {"nested": {"b": 1, "a": [0.1, None, True]}})
    lines = (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert verify_lines(lines) == (True, None)
    lines[1] = lines[1].replace('"b":1', '"b":2')
    assert verify_lines(lines) == (False, 1)
