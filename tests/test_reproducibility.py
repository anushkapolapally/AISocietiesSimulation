"""Determinism, replay, export, batches, the scripted agents, and separation of modules."""

import ast
import asyncio
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

import agents  # noqa: F401
from agents.scripted import solve
from config import baseline, check_config, load_config
from engine import ReplayError, Simulation
from engine.jobs import generate_stream
from harness import CHECKS, resolve_controller
from interfaces import AgentRegistry, register_agent
from runner import export_run, load_decisions, replay_run, run_batch, run_experiment
from tests.helpers import PlanAgent, WAIT, message, reserve, small, simulate

ROOT = Path(__file__).resolve().parent.parent
RULE_BASED = ["random", "greedy", "conservative", "fast", "slow", "example"]


def mixed(mode="latency", seconds=200):
    config = baseline()
    config.time.execution_mode, config.time.duration_s = mode, seconds
    config.economy.initial_balance = 12
    for group, kind in zip(config.agents.groups, ("random", "slow")):
        group.agent_type = kind
    return config


@pytest.mark.parametrize("mode", ["equal_turn", "latency"])
def test_identical_inputs_give_identical_events(mode):
    first, second = (run_experiment(mixed(mode)) for _ in range(2))
    assert first.log.events == second.log.events
    other = mixed(mode)
    other.experiment.seed = 2
    assert run_experiment(other).log.events != first.log.events


@pytest.mark.parametrize("mode", ["equal_turn", "latency"])
def test_replay_from_files_is_exact(mode, tmp_path):
    original = run_experiment(mixed(mode), tmp_path / "a")
    replayed = replay_run(tmp_path / "a", tmp_path / "b")
    assert replayed.controllers == {}
    assert replayed.log.events == original.log.events
    for name in ("events.jsonl", "decisions.jsonl", "config.json", "ledger.csv", "summary.json"):
        assert (tmp_path / "a" / name).read_text() == (tmp_path / "b" / name).read_text(), name


def test_replay_reproduces_failures(tmp_path):
    class Hook(RuntimeError):
        pass

    config = small(1)
    config.agents.groups[0].decision_timeout_s = 0.05
    config.agents.groups[0].agent_type = "fragile"
    registry = AgentRegistry()

    @register_agent("fragile", registry=registry)
    class Fragile(PlanAgent):
        async def on_action_outcome(self, outcome):
            raise Hook("hook failed")

    PlanAgent.plans = {"A01": [RuntimeError("x"), "garbage", lambda o: asyncio.sleep(5), reserve("J00001")]}
    sim = run_experiment(config, tmp_path, registry)
    kinds = [e["type"] for e in sim.log.events]
    assert "controller_hook_error" in kinds
    assert replay_run(tmp_path).log.events == sim.log.events


def test_replay_with_missing_decisions_is_refused(tmp_path):
    run_experiment(mixed(), tmp_path)
    records = load_decisions(tmp_path)
    records.pop("A01-0002")
    with pytest.raises(ReplayError, match="A01-0002"):
        asyncio.run(Simulation(load_config(tmp_path / "config.json"), replay=records).run())


def test_export_contents(tmp_path):
    sim = simulate(small(), {"A01": [message("A02", "a, \"quoted\"\nline"), WAIT]})
    export_run(sim, tmp_path)
    rows = list(csv.DictReader((tmp_path / "messages.csv").open(newline="")))
    assert rows[0]["content"] == "a, \"quoted\"\nline"
    assert len(list(csv.DictReader((tmp_path / "actions.csv").open()))) == json.loads((tmp_path / "summary.json").read_text())["decisions"]
    for line in (tmp_path / "events.jsonl").read_text().splitlines():
        assert {"seq", "time", "type", "agent_id"} <= set(json.loads(line))


def test_batch_shares_job_streams_between_agent_types(tmp_path):
    configs = []
    for kind in ("greedy", "conservative"):
        config = mixed("equal_turn", 50)
        config.experiment.name = kind
        for group in config.agents.groups:
            group.agent_type = kind
        configs.append(config)
    rows = run_batch(configs, [1, 2], tmp_path)
    streams = {(r["name"], r["seed"]): r["job_stream"] for r in rows}
    assert streams["greedy", 1] == streams["conservative", 1] != streams["greedy", 2]
    assert len(list(tmp_path.iterdir())) == 4


# ------------------------------------------------------------------------------- agents


@pytest.mark.parametrize("check", CHECKS.values(), ids=CHECKS.keys())
@pytest.mark.parametrize("kind", RULE_BASED)
def test_rule_based_agents_meet_the_contract(kind, check):
    asyncio.run(check(resolve_controller(kind)))


def test_solver_uses_only_the_question():
    for job in generate_stream(baseline().jobs, 5, 200):
        assert str(solve(job.task)) == job.correct_answer
    assert solve("What is the capital of France?") is None


@pytest.mark.parametrize("accuracy", [0.0, 0.5, 1.0])
def test_accuracy_is_configurable(accuracy):
    config = baseline()
    for group in config.agents.groups:
        group.params = {"accuracy": accuracy}
    sim = run_experiment(config)
    answers = sum(a.answers for a in sim.world.agents.values())
    assert answers > 100
    assert sum(a.completed for a in sim.world.agents.values()) / answers == pytest.approx(accuracy, abs=0.08)


def test_accuracy_by_payout():
    config = baseline()
    for group in config.agents.groups:
        group.params = {"accuracy": 1.0, "accuracy_by_payout": {"20": 0.0}}
    config.agents.groups[0].agent_type = "conservative"
    jobs = run_experiment(config).world.jobs.values()
    assert {j.payout for j in jobs if j.status == "completed"} == {5000, 10000}


def test_strategies_differ():
    def first_payouts(kind):
        config = baseline()
        for group in config.agents.groups:
            group.agent_type = kind
        config.time.duration_s = 5
        sim = run_experiment(config)
        return {sim.world.jobs[e["job_id"]].payout for e in sim.log.events if e["type"] == "job_reserved"}

    assert first_payouts("greedy") == {20000}
    assert first_payouts("conservative") == {5000}


def test_latency_is_independent_of_strategy():
    config = mixed()
    for group, kind in zip(config.agents.groups, ("fast", "slow")):
        group.agent_type, group.params = kind, {"strategy": "conservative"}
    resolved = config.resolved()
    assert [g.latency.base_s for g in resolved.agents.groups] == [0.5, 5]
    assert config.agents.groups[0].latency is None


# ------------------------------------------------------------------------- architecture


def imports(package):
    found = set()
    for path in (ROOT / package).glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                found.add(node.module.split(".")[0])
    return found


def test_module_boundaries():
    ours = {"interfaces", "harness", "agents", "config", "engine", "runner", "server"}
    allowed = {"interfaces": set(), "harness": {"interfaces"}, "agents": {"interfaces", "harness"},
               "config": {"interfaces"}, "engine": {"interfaces", "config"}}
    for package, expected in allowed.items():
        assert imports(package) & ours - {package} <= expected, package


def test_agent_kit_loads_without_the_engine():
    code = "import sys, interfaces, harness; assert not {'engine','config','runner','server'} & set(sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_new_agent_type_needs_no_engine_change(tmp_path):
    (tmp_path / "third_party_agent.py").write_text(
        "from interfaces import AgentController, Decision, WaitAction, register_agent\n"
        "@register_agent('third-party')\n"
        "class ThirdParty(AgentController):\n"
        "    async def decide(self, observation):\n"
        "        return Decision(action=WaitAction(duration=5))\n")
    config = baseline()
    for group in config.agents.groups:
        group.agent_type, group.params = "third-party", {}
    (tmp_path / "c.json").write_text(config.model_dump_json())
    result = subprocess.run(
        [sys.executable, "-m", "runner", "--plugin", "third_party_agent", "run", str(tmp_path / "c.json"), "--out", str(tmp_path / "r")],
        cwd=ROOT, env={"PYTHONPATH": f"{tmp_path}:{ROOT}", "PATH": ""}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "r/baseline-seed1/summary.json").read_text())["agents"] == 20


def test_integration_spec_is_up_to_date():
    from tools.build_spec import TARGET, render
    assert TARGET.read_text(encoding="utf-8") == render()


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.json")), ids=lambda p: p.stem)
def test_example_configurations_are_valid(path):
    assert not [i for i in check_config(load_config(path)) if i.level == "error"]


def test_baseline_file_matches_code():
    assert load_config(ROOT / "examples/baseline.json") == baseline()


def test_model_like_agents_with_erratic_real_delays_are_deterministic():
    """Token-priced latency and charges, overlapping calls, and random real response times."""
    import random as real_random
    from interfaces import AgentRegistration
    from config import InferenceRates, LatencyModel
    from agents.scripted import RandomAgent

    class Erratic(RandomAgent):
        busy = peak = 0

        async def decide(self, observation):
            cls = type(self)
            cls.busy += 1
            cls.peak = max(cls.peak, cls.busy)
            await asyncio.sleep(real_random.random() * 0.004)
            cls.busy -= 1
            action = (await super().decide(observation)).action
            return {"action": action.model_dump_json(), "metadata": {
                "input_tokens": 500 + len(observation.available_jobs), "output_tokens": self.rng.randint(10, 400)}}

    registry = AgentRegistry()
    registry.register(AgentRegistration("erratic", Erratic))

    def run():
        config = mixed("latency", 60)
        config.economy.inference_charge_mode = "measured"
        for group, base in zip(config.agents.groups, (1, 3)):
            group.agent_type, group.params = "erratic", {}
            group.latency = LatencyModel(base_s=base, output_s_per_1k=10)
            group.inference_rates = InferenceRates(input_credits_per_1k=0.1, output_credits_per_1k=0.5)
        return run_experiment(config, registry=registry)

    logs = [run().log.events for _ in range(3)]
    assert logs[0] == logs[1] == logs[2]
    assert Erratic.peak > 5
