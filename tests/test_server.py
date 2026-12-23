"""The interface server: configuration reaches the engine, and displayed state is the engine's state."""

import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

import agents  # noqa: F401
from config import baseline, load_config
from engine.report import snapshot
from server.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "saved")) as client:
        client.saved = tmp_path / "saved"
        yield client


def wait_for(client, status, limit=20):
    deadline = time.time() + limit
    while time.time() < deadline:
        state = client.get("/api/state").json()
        if state["status"] == status:
            return state
        time.sleep(0.02)
    raise AssertionError(f"never became {status}: {state['status']} {state.get('error')}")


def launch(client, **experiment):
    raw = baseline().model_dump(mode="json")
    raw["experiment"].update(experiment)
    client.post("/api/run", json=raw).raise_for_status()
    client.post("/api/control", json={"action": "speed", "speed": None})
    return raw


def test_schema_covers_every_parameter(client):
    data = client.get("/api/schema").json()
    assert data["baseline"] == baseline().model_dump(mode="json")
    assert {"random", "greedy", "conservative", "fast", "slow", "human"} <= {t["name"] for t in data["agent_types"]}


def test_changed_settings_reach_the_engine(client):
    raw = baseline().model_dump(mode="json")
    raw["agents"]["total"], raw["agents"]["groups"][0]["count"] = 13, 3
    raw["economy"]["initial_balance"], raw["time"]["duration_s"] = 42.5, 50
    raw["visibility"]["other_agents_balances"] = False
    client.post("/api/run", json=raw).raise_for_status()
    sim = client.app.state.session.sim
    assert len(sim.world.agents) == 13 and sim.config.visibility.other_agents_balances is False
    assert {e["balance_after"] for e in sim.ledger.entries if e["kind"] == "initial"} == {42.5}
    client.post("/api/control", json={"action": "speed", "speed": None})
    assert wait_for(client, "finished")["time"] == 50


def test_displayed_state_is_engine_state(client):
    launch(client)
    state = wait_for(client, "finished")
    sim = client.app.state.session.sim
    assert {k: state[k] for k in snapshot(sim)} == json.loads(json.dumps(snapshot(sim)))
    assert state["total_credits"] == sum(a.balance for a in sim.world.agents.values()) / 1000


def test_viewing_does_not_change_a_run(client):
    from runner import run_experiment
    launch(client)
    while client.get("/api/state").json()["status"] != "finished":
        client.get("/api/agents/A01").raise_for_status()
    assert client.app.state.session.sim.log.events == run_experiment(baseline()).log.events


def test_pause_step_resume_restart(client):
    client.post("/api/run", json=baseline().model_dump(mode="json")).raise_for_status()
    client.post("/api/control", json={"action": "pause"})
    time.sleep(0.1)
    before = client.get("/api/state").json()
    time.sleep(0.2)
    assert client.get("/api/state").json()["time"] == before["time"]
    client.post("/api/control", json={"action": "step"})
    time.sleep(0.2)
    after = client.get("/api/state").json()
    assert after["status"] == "paused"
    assert after["time"] == before["time"] + 5 or (before["time"] == 0 and after["time"] in (0, 5))
    client.post("/api/control", json={"action": "speed", "speed": None})
    client.post("/api/control", json={"action": "resume"})
    wait_for(client, "finished")
    client.post("/api/control", json={"action": "restart"})
    again = client.get("/api/state").json()
    assert again["run_id"] == before["run_id"] + 1
    wait_for(client, "finished")


def test_check_save_load(client):
    raw = baseline().model_dump(mode="json")
    raw["experiment"]["name"] = "my run"
    assert client.put("/api/configs/saved/my run", json=raw).status_code == 200
    assert load_config(client.saved / "my run.json").experiment.name == "my run"
    assert client.get("/api/configs").json() == [{"kind": "saved", "name": "my run"}]
    assert client.get("/api/configs/saved/my run").json() == raw
    assert client.get("/api/configs/saved/..%2Fsecret").status_code == 404
    raw["agents"]["total"] = 21
    assert client.post("/api/config/check", json=raw).json()["issues"][0]["path"] == "agents.total"
    assert client.post("/api/run", json=raw).status_code == 422
    raw["time"]["duration_s"] = None
    assert client.post("/api/config/check", json=raw).json()["issues"][0]["path"] == "time.duration_s"


def test_export(client):
    launch(client, name="abc", seed=5)
    wait_for(client, "finished")
    archive = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    assert {"abc-seed5/config.json", "abc-seed5/events.jsonl", "abc-seed5/decisions.jsonl"} <= set(archive.namelist())


def test_live_feed(client):
    launch(client)
    with client.websocket_connect("/api/live") as socket:
        seen = set()
        while seen < {"state", "charts"}:
            seen |= set(json.loads(socket.receive_text())) & {"state", "charts"}


def test_person_controls_an_agent(client):
    raw = baseline().model_dump(mode="json")
    raw["agents"]["total"], raw["time"]["duration_s"] = 1, 10
    raw["agents"]["groups"] = [{"name": "me", "count": 1, "agent_type": "human", "decision_timeout_s": None}]
    client.post("/api/run", json=raw).raise_for_status()
    client.post("/api/control", json={"action": "speed", "speed": None})
    for decision, action in (("A01-0001", {"action": "reserve_job", "job_id": "J00001"}), ("A01-0002", {"action": "wait", "duration": 5})):
        deadline = time.time() + 5
        while client.get("/api/state").json()["waiting_for_person"].get("A01") != decision and time.time() < deadline:
            time.sleep(0.02)
        assert client.post("/api/agents/A01/action", json={"action": "fly"}).status_code == 422
        assert client.post("/api/agents/A01/action?decision_id=A01-0000", json=action).status_code == 409
        assert client.post("/api/agents/A01/action", json=action).status_code == 200
        time.sleep(0.05)
    wait_for(client, "finished")
    assert [a["status"] for a in client.get("/api/agents/A01").json()["actions"]] == ["success", "success"]


def test_other_websites_are_refused(client):
    assert client.post("/api/control", json={"action": "pause"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 400


def test_page_is_served(client):
    assert "AI Society" in client.get("/").text
