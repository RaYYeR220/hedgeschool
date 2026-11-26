import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("HEDGESCHOOL_RUNS", str(tmp_path))
    monkeypatch.setenv("HEDGESCHOOL_OWNER_TOKEN", "sekret")
    import hedgeschool.server as server

    importlib.reload(server)
    from hedgeschool.log import RunLog

    log = RunLog(tmp_path / "r1" / "log.jsonl", "r1")
    log.append("school", "run.start", {"request": "x"})
    log.append("examiner", "tool.call", {"tool": "write_exam_generator", "private": "examiner"})
    log.append("school", "receipt", {"spent_usd": 1.0})
    return TestClient(server.create_app())


def test_list_and_verify(app_client):
    runs = app_client.get("/api/runs").json()
    assert runs[0]["run_id"] == "r1" and runs[0]["request"] == "x"
    v = app_client.get("/api/runs/r1/verify").json()
    assert v["ok"] and v["events"] == 3


def test_replay_stream_of_finished_run(app_client):
    with app_client.stream("GET", "/api/runs/r1/events") as r:
        body = "".join(r.iter_text())
    assert body.count("data: ") == 3
    assert "write_exam_generator" in body  # finished runs are replayed in full


def test_owner_needed_to_decide_or_enroll(app_client):
    assert app_client.post("/api/runs/r1/approvals/a1", json={"approved": True}).status_code == 401
    assert app_client.post("/api/enroll", json={"request": "x"}).status_code == 401
    r = app_client.post("/api/enroll", json={"request": "x"}, headers={"X-Owner-Token": "sekret"})
    assert r.status_code == 503  # replay-only server
