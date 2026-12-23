"""The configuration matches the specification, and incompatible settings are found."""

import pytest
from pydantic import ValidationError

import agents  # noqa: F401
from config import SimulationConfig, baseline, check_config, has_errors, load_config, save_config
from engine import ConfigurationError, Simulation


def paths(config, level="error"):
    return {i.path for i in check_config(config) if i.level == level}


def test_baseline_matches_specification():
    c = baseline()
    assert check_config(c) == []
    assert (c.agents.total, [g.count for g in c.agents.groups]) == (20, [10, 10])
    assert (c.economy.initial_balance, c.economy.upkeep_charge, c.economy.upkeep_interval_s) == (100, 3, 10)
    assert (c.jobs.release_interval_s, c.jobs.jobs_per_release, c.jobs.reservation_duration_s) == (10, 10, 30)
    assert [(d.payout, d.share) for d in c.jobs.difficulties] == [(5, 0.5), (10, 0.3), (20, 0.2)]
    assert (c.jobs.max_reservations_per_job, c.time.max_actions_per_agent) == (1, 1)
    assert (c.economy.bankruptcy_threshold, c.economy.reactivation_permitted) == (0, True)
    assert (c.time.duration_s, c.communication.token_limit) == (1000, 100)


@pytest.mark.parametrize("section,name,value,path", [
    ("agents", "total", 21, "agents.total"),
    ("jobs", "max_reservations_per_job", 2, "jobs.max_reservations_per_job"),
    ("time", "max_actions_per_agent", 2, "time.max_actions_per_agent"),
    ("economy", "inference_charge_mode", "equalized", "economy.equalized_charge"),
    ("economy", "inference_charge_mode", "measured", "agents.groups.0.inference_rates"),
    ("economy", "initial_balance", 0, "economy.initial_balance"),
    ("time", "wait_min_s", 90, "time.wait_min_s"),
    ("jobs", "question_source", "file", "jobs.question_file"),
    ("visibility", "correct_job_answers", True, "visibility.correct_job_answers"),
    ("visibility", "other_agents_private_memories", True, "visibility.other_agents_private_memories"),
])
def test_errors_block_a_run(section, name, value, path):
    config = baseline()
    setattr(getattr(config, section), name, value)
    assert path in paths(config)
    with pytest.raises(ConfigurationError):
        Simulation(config)


def test_group_errors():
    config = baseline()
    config.agents.groups[0].agent_type = "missing"
    config.agents.groups[1].params = {"acuracy": 1}
    config.jobs.difficulties[0].share = 0.4
    assert paths(config) == {"agents.groups.0.agent_type", "agents.groups.1.params", "jobs.difficulties"}


def test_warnings():
    config = baseline()
    config.time.decision_interval_s = 30
    config.jobs.jobs_per_release = 7
    assert paths(config, "warning") == {"time.decision_interval_s", "jobs.difficulties"}
    assert not has_errors(check_config(config))


def test_save_and_load(tmp_path):
    config = baseline()
    config.experiment.seed = 9
    save_config(config, tmp_path / "c.json")
    assert load_config(tmp_path / "c.json") == config


@pytest.mark.parametrize("bad", [
    {"jobs": {"typo": 1}}, {"time": {"duration_s": -1}}, {"economy": {"upkeep_charge": 0.00001}},
    {"economy": {"upkeep_charge": float("nan")}}, {"experiment": {"name": "../x"}},
])
def test_structural_errors(bad):
    with pytest.raises(ValidationError):
        SimulationConfig.model_validate(bad)


def test_every_setting_is_described_for_the_interface():
    schema = SimulationConfig.model_json_schema()
    for section in schema["properties"].values():
        name = section["$ref"].rsplit("/", 1)[-1]
        for key, prop in schema["$defs"][name]["properties"].items():
            assert prop["label"] and prop["origin"] in ("spec", "approved", "proposed"), key
