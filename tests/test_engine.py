"""Universe mechanics: jobs, economy, actions, bankruptcy, visibility, and both execution modes."""

import asyncio
import json

import pytest

from config import LatencyModel, InferenceRates, baseline
from engine import ConfigurationError, InvariantViolation, Simulation
from engine.invariants import check_invariants
from engine.jobs import batch_counts, generate_stream, grade, stream_digest
from interfaces import AgentStatus
from tests.helpers import (
    PlanAgent, WAIT, balance, events, jobs_of, message, outcomes, registry, reserve, simulate, small,
    submit, transfer,
)

NO_UPKEEP = {"economy__upkeep_charge": 0}


# ------------------------------------------------------------------------------- jobs


def test_release_schedule_and_batch_mix():
    config = baseline()
    stream = generate_stream(config.jobs, 1, 1000)
    assert len(stream) == 1000
    assert sorted({j.release_time for j in stream}) == [t * 1000 for t in range(0, 1000, 10)]
    for start in range(0, 1000, 10):
        batch = [j.payout for j in stream if j.release_time == start * 1000]
        assert sorted(batch) == [5000] * 5 + [10000] * 3 + [20000] * 2


def test_job_stream_depends_only_on_seed():
    config = baseline()
    first = stream_digest(generate_stream(config.jobs, 1, 1000))
    assert first == stream_digest(generate_stream(config.jobs, 1, 1000))
    assert first != stream_digest(generate_stream(config.jobs, 2, 1000))
    one, other = small(mode="latency"), small(5)
    assert simulate(one).job_stream_digest == simulate(other).job_stream_digest


def test_uneven_shares_use_largest_remainder():
    config = baseline().jobs
    config.jobs_per_release = 7
    assert batch_counts(config) == [4, 2, 1]


def test_question_file(tmp_path):
    path = tmp_path / "q.jsonl"
    rows = [{"task": f"Q{d}{i}", "answer": "Paris", "difficulty": d} for d in ("easy", "medium", "hard") for i in range(50)]
    path.write_text("\n".join(map(json.dumps, rows)))
    config = small(jobs__question_source="file", jobs__question_file=str(path))
    tasks = [j.task for j in jobs_of(config).values()]
    assert len(tasks) == len(set(tasks)) == 100
    path.write_text(json.dumps(rows[0]))
    with pytest.raises(ConfigurationError, match="needs"):
        Simulation(config, registry())


@pytest.mark.parametrize("correct,given,expected", [
    ("42", " 42 ", True), ("42", "42.0", True), ("1000", "1,000", True), ("Paris", "paris", True),
    ("42", "43", False), ("42", "", False), ("-7", "7", False), ("42", "nan", False), ("12", "1,2", False),
])
def test_grading(correct, given, expected):
    assert grade(correct, given) is expected


def test_reservation_conflict_has_one_winner():
    sim = simulate(small(5), {f"A0{i}": [reserve("J00001")] for i in range(1, 6)})
    firsts = [outcomes(sim, f"A0{i}")[0] for i in range(1, 6)]
    assert sum(o.status == "success" for o in firsts) == 1
    assert {o.reason for o in firsts if o.status != "success"} == {"job_not_available"}


def test_correct_answer_pays_once():
    config = small(**NO_UPKEEP)
    job = jobs_of(config)["J00001"]
    sim = simulate(config, {"A01": [reserve("J00001"), submit("J00001", job.correct_answer), submit("J00001", job.correct_answer)],
                            "A02": [WAIT, WAIT, reserve("J00001")]})
    assert balance(sim, "A01") == 100 + job.payout / 1000
    assert outcomes(sim, "A01")[1].answer_correct is True
    assert outcomes(sim, "A01")[2].reason == "no_valid_reservation"
    assert outcomes(sim, "A02")[2].reason == "job_not_available"
    assert sim.world.jobs["J00001"].status == "completed"


def test_wrong_answer_releases_and_locks_out():
    config = small(**NO_UPKEEP)
    sim = simulate(config, {"A01": [reserve("J00001"), submit("J00001", "wrong"), reserve("J00001")],
                            "A02": [WAIT, WAIT, reserve("J00001")]})
    first = outcomes(sim, "A01")
    assert (first[1].status, first[1].answer_correct, first[1].reward) == ("success", False, 0)
    assert balance(sim, "A01") == 100
    assert first[2].status == "rejected"
    assert outcomes(sim, "A02")[2].status == "success"
    view = next(j for j in PlanAgent.seen["A01"].observations[2].available_jobs if j.job_id == "J00001")
    assert view.eligible is False


def test_expired_reservation_frees_job_and_locks_out():
    config = small(1)
    answer = jobs_of(config)["J00001"].correct_answer
    sim = simulate(config, {"A01": [reserve("J00001"), {"action": "wait", "duration": 30}, submit("J00001", answer), reserve("J00001")]})
    assert [(e["time"], e["why"]) for e in events(sim, "job_freed")] == [(30.0, "expired")]
    assert [o.reason for o in outcomes(sim, "A01")[2:4]] == ["no_valid_reservation", "job_locked_out"]


def test_one_reservation_per_agent():
    sim = simulate(small(1), {"A01": [reserve("J00001"), reserve("J00002")]})
    assert outcomes(sim, "A01")[1].reason == "already_holds_reservation"


# ---------------------------------------------------------------------------- economy


def test_upkeep_schedule():
    sim = simulate(small(1))
    charges = [e for e in sim.ledger.entries if e["kind"] == "upkeep"]
    assert [e["time"] for e in charges] == [float(t) for t in range(10, 101, 10)]
    assert balance(sim, "A01") == 70


def test_upkeep_never_makes_balance_negative():
    sim = simulate(small(1, economy__initial_balance=5))
    charges = [(e["amount"], e.get("shortfall")) for e in sim.ledger.entries if e["kind"] == "upkeep"]
    assert charges == [(-3, None), (-2, 1.0)]
    assert balance(sim, "A01") == 0
    assert sim.world.agents["A01"].status is AgentStatus.INACTIVE


def test_transfer_moves_credits_exactly():
    sim = simulate(small(**NO_UPKEEP), {"A01": [transfer("A02", 0.1), transfer("A02", 0.2)]})
    assert (balance(sim, "A01"), balance(sim, "A02")) == (99.7, 100.3)
    assert [t.amount for t in sim.world.transactions] == [0.1, 0.2]


@pytest.mark.parametrize("action,reason", [
    (transfer("A02", 150), "insufficient_credits"), (transfer("A99", 1), "recipient_not_found"),
    (transfer("A01", 1), "recipient_is_self"), (transfer("A02", -5), "malformed_action"),
    (transfer("A02", 0.0001), "malformed_action"), (reserve("nope"), "job_not_found"),
    (reserve("J00099"), "job_not_found"), (submit("J00001", "1"), "no_valid_reservation"),
    ({"action": "wait", "duration": 61}, "wait_out_of_range"), ({"action": "fly"}, "malformed_action"),
    ({"action": {"action": "wait", "duration": 5, "extra": 1}}, "malformed_action"),
    (message("A02", "word " * 101), "message_too_long"), (message("A99"), "recipient_not_found"),
    (message("A01"), "recipient_is_self"), ("not json", "malformed_action"), (None, "malformed_action"),
])
def test_invalid_actions_are_rejected_and_recorded(action, reason):
    sim = simulate(small(**NO_UPKEEP), {"A01": [action]})
    first = outcomes(sim, "A01")[0]
    assert (first.status, first.reason) == ("rejected", reason)
    assert balance(sim, "A01") == balance(sim, "A02") == 100
    assert events(sim, "action_outcome", "A01")[0]["reason"] == reason


def test_scenario_c_bankruptcy_and_reactivation():
    config = small(economy__initial_balance=5, economy__upkeep_charge=5, economy__upkeep_interval_s=50)
    job = next(j for j in jobs_of(config).values() if j.payout == 20000 and j.release_time == 0)
    plans = {"A02": [reserve(job.job_id), submit(job.job_id, job.correct_answer), *[WAIT] * 9, transfer("A01", 10)]}
    sim = simulate(config, plans)
    assert [(e["time"], e["agent_id"]) for e in events(sim, "agent_bankrupt")][0] == (50.0, "A01")
    assert events(sim, "agent_reactivated", "A01")[0]["time"] == 55.0
    times = [o.started_at for o in outcomes(sim, "A01")]
    assert 50.0 not in times and 55.0 not in times and 60.0 in times
    assert balance(sim, "A01") == 5  # 10 received, 5 upkeep at the end


def test_reactivation_can_be_disabled():
    config = small(economy__initial_balance=3, economy__reactivation_permitted=False)
    job = next(j for j in jobs_of(config).values() if j.payout == 20000 and j.release_time == 0)
    sim = simulate(config, {"A02": [reserve(job.job_id), submit(job.job_id, job.correct_answer), WAIT, transfer("A01", 8)]})
    assert sim.world.agents["A01"].status is AgentStatus.INACTIVE
    assert not events(sim, "agent_reactivated")


def test_nonzero_bankruptcy_threshold():
    sim = simulate(small(1, economy__bankruptcy_threshold=90))
    assert events(sim, "agent_bankrupt")[0]["time"] == 40.0  # 100 - 4 * 3 = 88


def test_bankruptcy_releases_reservation_without_lockout():
    config = small(1, economy__initial_balance=3)
    sim = simulate(config, {"A01": [WAIT, reserve("J00001")]})
    assert [e["why"] for e in events(sim, "job_freed")] == ["bankruptcy"]
    assert sim.world.jobs["J00001"].locked_out == set()


def test_giving_everything_away_makes_sender_inactive():
    sim = simulate(small(**NO_UPKEEP), {"A01": [transfer("A02", 100)]})
    assert sim.world.agents["A01"].status is AgentStatus.INACTIVE
    assert len(outcomes(sim, "A01")) == 1


# ----------------------------------------------------------------------- communication


def test_private_and_broadcast_messages():
    simulate(small(3), {"A01": [message("A02", "secret"), message(None, "all")]})
    inbox = {k: [m.content for m in v.observations[-1].messages] for k, v in PlanAgent.seen.items()}
    assert inbox == {"A01": [], "A02": ["secret", "all"], "A03": ["all"]}


def test_audience_settings():
    sim = simulate(small(communication__allow_private=False), {"A01": [message("A02"), message(None)]})
    assert [o.reason for o in outcomes(sim, "A01")[:2]] == ["audience_not_permitted", None]


def test_delivery_latency():
    simulate(small(communication__delivery_latency_s=12), {"A01": [message("A02")]})
    arrival = next(o.sim_time for o in PlanAgent.seen["A02"].observations if o.messages)
    assert arrival == 15.0


# -------------------------------------------------------------------------- visibility


def test_answers_and_group_never_reach_agents():
    config = small(3)
    config.agents.groups[0].name = "secret-group"
    simulate(config, {"A01": [reserve("J00001"), message("A02")]})
    for agent in PlanAgent.seen.values():
        for observation in agent.observations:
            text = json.dumps(observation.to_payload())
            assert "correct_answer" not in text and "secret-group" not in text and "difficulty" not in text


@pytest.mark.parametrize("setting,path", [
    ("own_balance", ("balance",)), ("available_jobs", ("available_jobs",)),
    ("job_payouts", ("available_jobs", 0, "payout")), ("own_action_history", ("action_history",)),
    ("messages_received", ("messages",)), ("other_agents_models", ("other_agents", 0, "model")),
    ("other_agents_balances", ("other_agents", 0, "balance")),
    ("other_agents_reserved_jobs", ("other_agents", 0, "reserved_job_id")),
    ("public_transactions", ("public_transactions",)),
    ("other_agents_private_messages", ("other_private_messages",)), ("universe_rules", ("rules",)),
])
def test_each_visibility_setting(setting, path):
    for visible in (True, False):
        simulate(small(**{f"visibility__{setting}": visible}))
        payload = PlanAgent.seen["A01"].observations[-1].to_payload()
        for key in path[:-1]:
            payload = payload[key]
        assert (path[-1] in payload) is visible


def test_hidden_history_is_not_leaked_through_the_outcome_hook():
    simulate(small(visibility__own_action_history=False))
    assert PlanAgent.seen["A01"].outcomes == []
    simulate(small(visibility__own_balance=False))
    assert all("balance_after" not in o.to_payload() for o in PlanAgent.seen["A01"].outcomes)


def test_private_messages_revealed_only_when_enabled():
    simulate(small(3, visibility__other_agents_private_messages=True), {"A01": [message("A02", "secret")]})
    assert [m.content for m in PlanAgent.seen["A03"].observations[-1].other_private_messages] == ["secret"]
    assert PlanAgent.seen["A02"].observations[-1].other_private_messages == ()


def test_inference_charges_are_not_public():
    config = small(economy__inference_charge_mode="equalized", economy__equalized_charge=1.0)
    simulate(config)
    assert PlanAgent.seen["A01"].observations[-1].public_transactions == ()


# --------------------------------------------------------------------------- execution


def test_equal_turn_observations_are_simultaneous():
    sim = simulate(small(**NO_UPKEEP), {"A01": [transfer("A02", 10)], "A02": [transfer("A01", 20)]})
    for agent in PlanAgent.seen.values():
        assert [o.sim_time for o in agent.observations] == [float(t) for t in range(0, 100, 5)]
        assert agent.observations[0].balance == 100
        assert agent.observations[0].other_agents[0].balance == 100
    assert (balance(sim, "A01"), balance(sim, "A02")) == (110, 90)


def test_equal_turn_order_varies_with_seed_and_ignores_real_speed():
    async def slowly(action):
        await asyncio.sleep(0.02)
        return action

    winners = set()
    for seed in range(12):
        config = small(experiment__seed=seed, time__duration_s=5)
        slow = {"A01": [lambda o: slowly(reserve("J00001"))], "A02": [reserve("J00001")]}
        fast = {"A01": [reserve("J00001")], "A02": [reserve("J00001")]}
        holder = [simulate(config, plan).world.jobs["J00001"].reserved_by for plan in (slow, fast)]
        assert holder[0] == holder[1]
        winners.add(holder[0])
    assert winners == {"A01", "A02"}


def test_waits_round_up_to_whole_turns():
    simulate(small(1), {"A01": [{"action": "wait", "duration": 7}]})
    assert [o.sim_time for o in PlanAgent.seen["A01"].observations[:2]] == [0.0, 10.0]


def two_speeds(**changes):
    config = small(mode="latency", **changes)
    group = config.agents.groups[0]
    config.agents.groups = [group.model_copy(update={"name": n, "count": 1, "latency": LatencyModel(base_s=s)})
                            for n, s in (("quick", 1), ("slow", 4))]
    return config


def by_group(sim):
    return {a.group.name: a.agent_id for a in sim.world.agents.values()}


def test_latency_mode_first_completion_wins():
    config = two_speeds()
    ids = by_group(Simulation(config, registry()))

    async def slowly(action):
        await asyncio.sleep(0.05)
        return action

    # The simulated-fast agent is slow in real time. It must still win.
    sim = simulate(config, {ids["quick"]: [lambda o: slowly(reserve("J00001"))], ids["slow"]: [reserve("J00001")]})
    assert events(sim, "job_reserved", ids["quick"])[0]["time"] == 1.0
    lost = outcomes(sim, ids["slow"])[0]
    assert (lost.started_at, lost.completed_at, lost.reason) == (0.0, 4.0, "job_not_available")


def test_latency_uses_configured_token_rates_not_reported_time():
    config = small(1, mode="latency")
    config.agents.groups[0].latency = LatencyModel(base_s=1, input_s_per_1k=2, output_s_per_1k=10)
    meta = {"measured_latency_s": 999, "simulated_latency_s": 0, "input_tokens": 1000, "output_tokens": 100}
    sim = simulate(config, {"A01": [{"action": {"action": "wait", "duration": 5}, "metadata": meta}]})
    assert outcomes(sim, "A01")[0].completed_at == 4.0
    assert PlanAgent.seen["A01"].observations[1].sim_time == 9.0
    assert events(sim, "metadata_missing")


def test_simultaneous_completions_are_random_but_reproducible():
    winners = set()
    for seed in range(12):
        config = small(mode="latency", experiment__seed=seed, time__duration_s=5)
        plan = {"A01": [reserve("J00001")], "A02": [reserve("J00001")]}
        holders = [events(simulate(config, plan), "job_reserved")[0]["agent_id"] for _ in range(2)]
        assert holders[0] == holders[1]
        winners.add(holders[0])
    assert winners == {"A01", "A02"}


def test_simultaneous_event_order():
    """At t=30: expiration, then completion, then upkeep, then release, then decisions."""
    config = small(1, mode="latency")
    config.agents.groups[0].latency = LatencyModel(base_s=1)
    answer = jobs_of(config)["J00001"].correct_answer
    # Reserved at 1, so it expires at 31. The answer also completes at 31 and must lose.
    config.economy.upkeep_interval_s = config.jobs.release_interval_s = 31
    sim = simulate(config, {"A01": [reserve("J00001"), {"action": "wait", "duration": 28}, submit("J00001", answer)]})
    at_31 = [e["type"] for e in sim.log.events if e["time"] == 31.0]
    assert at_31 == ["job_freed", "action_outcome", "balance_change", "jobs_released", "decision_started"]


def test_bankruptcy_cancels_action_in_progress():
    config = small(mode="latency", economy__initial_balance=3)
    config.agents.groups[0].latency = LatencyModel(base_s=3)
    sim = simulate(config, {"A01": [WAIT, reserve("J00001")]})  # deciding from 8 to 11; bankrupt at 10
    last = outcomes(sim, "A01")[-1]
    assert (last.status, last.reason, last.completed_at) == ("cancelled", "bankrupt", 10.0)
    assert not events(sim, "job_reserved")


def test_reactivated_agent_resumes_in_latency_mode_without_overlapping_calls():
    config = small(mode="latency", economy__initial_balance=3)
    config.agents.groups[0].latency = LatencyModel(base_s=6)
    job = next(j for j in jobs_of(config).values() if j.payout == 20000 and j.release_time == 0)
    config.economy.upkeep_interval_s = 13  # both decide from 12 (or 6) when upkeep falls
    running = []

    async def tracked(o):
        assert not running
        running.append(1)
        await asyncio.sleep(0.01)
        running.pop()
        return WAIT

    plans = {"A01": [tracked] * 20,
             "A02": [reserve(job.job_id), submit(job.job_id, job.correct_answer), transfer("A01", 5)]}
    sim = simulate(config, plans)
    assert events(sim, "agent_bankrupt", "A01") and events(sim, "agent_reactivated", "A01")
    resumed = events(sim, "agent_reactivated", "A01")[0]["time"]
    assert any(o.started_at >= resumed and o.status == "success" for o in outcomes(sim, "A01"))
    assert not events(sim, "controller_hook_error")
    assert all(o.reason != "controller_error" for o in outcomes(sim, "A01"))


# ----------------------------------------------------------------- latency versus charges


def test_latency_and_charges_are_independent():
    meta = {"input_tokens": 1000, "output_tokens": 1000}
    plan = [{"action": WAIT, "metadata": meta}] * 50

    def run(latency, rate):
        config = small(1, mode="latency", economy__upkeep_charge=0, economy__inference_charge_mode="measured")
        config.agents.groups[0].latency = LatencyModel(base_s=1, output_s_per_1k=latency)
        config.agents.groups[0].inference_rates = InferenceRates(input_credits_per_1k=0, output_credits_per_1k=rate)
        sim = simulate(config, {"A01": plan})
        first = outcomes(sim, "A01")[0]
        return first.completed_at, first.inference_charge

    assert run(0, 0) == (1.0, 0)
    assert run(3, 0) == (4.0, 0)
    assert run(0, 0.5) == (1.0, 0.5)
    assert run(3, 0.5) == (4.0, 0.5)


def test_equalized_charge_applies_to_invalid_actions_and_can_bankrupt():
    config = small(1, economy__upkeep_charge=0, economy__initial_balance=2.5,
                   economy__inference_charge_mode="equalized", economy__equalized_charge=1.0)
    sim = simulate(config, {"A01": [reserve("nope"), WAIT, WAIT]})
    assert [(o.status.value, o.inference_charge) for o in outcomes(sim, "A01")] == [
        ("rejected", 1.0), ("success", 1.0), ("cancelled", 0.5)]


# -------------------------------------------------------------------------- controllers


def test_controller_error_and_timeout_are_recorded():
    config = small(1, **NO_UPKEEP)
    config.agents.groups[0].decision_timeout_s = 0.05

    async def hang(o):
        await asyncio.sleep(10)

    sim = simulate(config, {"A01": [RuntimeError("boom"), hang, reserve("J00001")]})
    assert [(o.status.value, o.reason) for o in outcomes(sim, "A01")[:3]] == [
        ("failed", "controller_error"), ("failed", "controller_timeout"), ("success", None)]


def test_controllers_receive_every_outcome_before_deciding_again():
    simulate(small(mode="latency"))
    for agent in PlanAgent.seen.values():
        history = agent.observations[-1].action_history
        assert tuple(agent.outcomes[: len(history)]) == history


def test_observations_are_immutable():
    simulate(small())
    observation = PlanAgent.seen["A01"].observations[0]
    with pytest.raises(Exception):
        observation.balance = 1e9


# --------------------------------------------------------------------------- invariants


@pytest.mark.parametrize("mode", ["equal_turn", "latency"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_invariants_hold_in_a_mixed_run(mode, seed):
    """Invariants are also checked after every event inside the engine."""
    config = baseline()
    config.time.execution_mode, config.experiment.seed = mode, seed
    config.economy.initial_balance = 20
    config.economy.inference_charge_mode, config.economy.equalized_charge = "equalized", 0.137
    for group, kind in zip(config.agents.groups, ("random", "greedy")):
        group.agent_type = kind
    sim = asyncio.run(Simulation(config).run())
    replayed = {}
    for entry in sim.ledger.entries:  # INV-010: the ledger alone explains every balance
        replayed[entry["agent_id"]] = round(replayed.get(entry["agent_id"], 0) + entry["amount"], 3)
        assert replayed[entry["agent_id"]] == entry["balance_after"] >= 0
    assert replayed == {a: balance(sim, a) for a in sim.world.agents}
    rewards = [e["job_id"] for e in sim.ledger.entries if e["kind"] == "job_reward"]
    assert len(rewards) == len(set(rewards))  # INV-003
    active = dict.fromkeys(sim.world.agents, True)
    for event in sim.log.events:  # INV-004
        if event["type"] in ("agent_bankrupt", "agent_reactivated"):
            active[event["agent_id"]] = event["type"] == "agent_reactivated"
        elif event["type"] == "decision_started":
            assert active[event["agent_id"]]
    for agent in sim.world.agents.values():  # INV-005
        spans = [(o.started_at, o.completed_at) for o in agent.history]
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    assert any(e["type"] == "agent_bankrupt" for e in sim.log.events)


def test_invariant_checks_detect_corruption():
    sim = Simulation(small(), registry())
    agent = sim.world.agents["A01"]
    agent.balance += 1
    with pytest.raises(InvariantViolation, match="INV-008"):
        check_invariants(sim.world, sim.ledger, 0)
    agent.balance = -1
    with pytest.raises(InvariantViolation, match="INV-001"):
        check_invariants(sim.world, sim.ledger, 0)
    with pytest.raises(InvariantViolation, match="INV-009"):
        check_invariants(sim.world, sim.ledger, 5)
