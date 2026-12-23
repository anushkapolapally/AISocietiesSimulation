"""Read-only, researcher-facing views of a run.

These include state that agents may not see, such as group membership. They must never be
passed to a controller. Nothing here changes the simulation.
"""

from __future__ import annotations

from typing import Any

from .simulation import Simulation
from .units import from_milli
from .world import AgentState


def _ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def gini(values: list[float]) -> float | None:
    """Gini coefficient of non-negative values: 0 is equal, near 1 is concentrated."""
    total, n = sum(values), len(values)
    if not total:
        return None
    weighted = sum(rank * value for rank, value in enumerate(sorted(values), 1))
    return round(2 * weighted / (n * total) - (n + 1) / n, 4)


def agent_row(agent: AgentState) -> dict[str, Any]:
    last = agent.history[-1] if agent.history else None
    return {
        "agent_id": agent.agent_id, "group": agent.group.name, "agent_type": agent.group.agent_type,
        "model_label": agent.group.model_label, "balance": from_milli(agent.balance),
        "status": agent.status.value, "current_action": agent.current_action,
        "last_action": (last.action or {}).get("action") if last else None,
        "last_status": last.status.value if last else None,
        "reserved_job": agent.reserved_job.job_id if agent.reserved_job else None,
        "reservations": agent.reservations, "answers": agent.answers, "completed": agent.completed,
        "success_rate": _ratio(agent.completed, agent.answers), "earned": from_milli(agent.earned),
        "received": from_milli(agent.received), "spent": from_milli(agent.spent),
    }


def group_rows(sim: Simulation) -> list[dict[str, Any]]:
    decisions: dict[str, list] = {}
    for record in sim.decisions:
        decisions.setdefault(sim.world.agents[record.agent_id].group.name, []).append(record)
    rows = []
    for group in sim.config.agents.groups:
        members = [a for a in sim.world.agents.values() if a.group.name == group.name]
        records = decisions.get(group.name, [])
        count = len(records) or 1
        answers = sum(a.answers for a in members)
        rows.append({
            "group": group.name, "agent_type": group.agent_type, "agents": len(members),
            "active": sum(a.active for a in members),
            "total_balance": from_milli(sum(a.balance for a in members)),
            "mean_balance": round(from_milli(sum(a.balance for a in members)) / len(members), 3) if members else None,
            "earned": from_milli(sum(a.earned for a in members)),
            "reservations": sum(a.reservations for a in members), "answers": answers,
            "completed": sum(a.completed for a in members),
            "success_rate": _ratio(sum(a.completed for a in members), answers),
            "decisions": len(records),
            "mean_simulated_latency_s": round(sum(r.official_latency_s or 0 for r in records) / count, 4),
            "mean_measured_latency_s": round(sum(r.metadata.measured_latency_s if r.metadata else 0 for r in records) / count, 6),
            "input_tokens": sum((r.metadata.input_tokens or 0) if r.metadata else 0 for r in records),
            "output_tokens": sum((r.metadata.output_tokens or 0) if r.metadata else 0 for r in records),
            "inference_charges": round(sum(r.inference_charge for r in records), 3),
            "inference_cost_usd": round(sum((r.metadata.inference_cost_usd or 0) if r.metadata else 0 for r in records), 6),
        })
    return rows


def summary(sim: Simulation) -> dict[str, Any]:
    agents, jobs = list(sim.world.agents.values()), list(sim.world.jobs.values())
    outcomes: dict[str, int] = {}
    reasons: dict[str, int] = {}
    for agent in agents:
        for outcome in agent.history:
            outcomes[outcome.status.value] = outcomes.get(outcome.status.value, 0) + 1
            if outcome.reason:
                reasons[outcome.reason.value] = reasons.get(outcome.reason.value, 0) + 1
    kinds: dict[str, int] = {}
    for event in sim.log.events:
        kinds[event["type"]] = kinds.get(event["type"], 0) + 1
    return {
        "name": sim.config.experiment.name, "seed": sim.config.experiment.seed, "finished": sim.finished,
        "simulated_time_s": from_milli(sim.world.now), "job_stream": sim.job_stream_digest,
        "agents": len(agents), "active_agents": sum(a.active for a in agents),
        "bankruptcies": kinds.get("agent_bankrupt", 0), "reactivations": kinds.get("agent_reactivated", 0),
        "total_credits": from_milli(sum(a.balance for a in agents)),
        "credits_created": from_milli(sim.ledger.created), "credits_removed": from_milli(sim.ledger.destroyed),
        "gini": gini([a.balance for a in agents]), "jobs_released": len(jobs),
        "jobs_completed": sum(j.status == "completed" for j in jobs),
        "messages": len(sim.world.messages),
        "transfers": sum(t.kind == "transfer" for t in sim.world.transactions),
        "decisions": len(sim.decisions), "outcomes": outcomes, "failure_reasons": reasons, "groups": group_rows(sim),
    }


def snapshot(sim: Simulation, events: int = 60) -> dict[str, Any]:
    """The live state for the interface."""
    open_jobs = [sim.world.open_jobs[k] for k in sorted(sim.world.open_jobs)]
    agents = [agent_row(a) for a in sim.world.agents.values()]
    return {
        "time": from_milli(sim.world.now), "duration": sim.config.time.duration_s, "finished": sim.finished,
        "active": sum(a["status"] == "active" for a in agents), "agents": agents,
        "total_credits": round(sum(a["balance"] for a in agents), 3),
        "jobs": {
            "released": len(sim.world.jobs), "completed": len(sim.world.jobs) - len(open_jobs),
            "available": sum(j.status == "available" for j in open_jobs),
            "reserved": sum(j.status == "reserved" for j in open_jobs),
            "open": [{
                "job_id": j.job_id, "task": j.task, "payout": from_milli(j.payout), "difficulty": j.difficulty,
                "status": j.status, "reserved_by": j.reserved_by,
                "deadline": from_milli(j.reservation_deadline) if j.reservation_deadline is not None else None,
            } for j in sorted(open_jobs, key=lambda j: (j.status != "reserved", j.job_id))[:200]],
        },
        "events": [e for e in sim.log.events[-600:] if e["type"] not in ("decision_started", "balance_change", "message_delivered")][-events:],
        "messages": [m.model_dump(mode="json") for m in sim.world.messages[-events:]],
        "transactions": [t.model_dump(mode="json") for t in sim.world.transactions[-events:]],
    }


def charts(sim: Simulation) -> dict[str, Any]:
    return {
        "agents": [{"agent_id": a.agent_id, "group": a.group.name} for a in sim.world.agents.values()],
        "series": sim.series, "groups": group_rows(sim),
    }


def agent_detail(sim: Simulation, agent_id: str) -> dict[str, Any]:
    agent = sim.world.agents[agent_id]
    controller = sim.controllers.get(agent_id)
    try:
        memory, memory_error = (controller.inspect_memory() if controller else None), None
    except Exception as error:  # a researcher view must not stop the run
        memory, memory_error = None, f"{type(error).__name__}: {error}"
    job_events = ("job_reserved", "job_freed", "answer_graded")
    index = list(sim.world.agents).index(agent_id)
    return {
        **agent_row(agent),
        "balances": [[p["time"], p["balances"][index]] for p in sim.series],
        "actions": [o.model_dump(mode="json") for o in agent.history],
        "transactions": [e for e in sim.ledger.entries if e["agent_id"] == agent_id],
        "jobs": [e for e in sim.log.events if e["agent_id"] == agent_id and e["type"] in job_events],
        "messages": [
            {**m.model_dump(mode="json"), "direction": "sent" if m.sender_id == agent_id else "received"}
            for m in sim.world.messages if agent_id == m.sender_id or m in agent.inbox
        ],
        "observation": agent.last_observation.to_payload() if agent.last_observation else None,
        "memory": memory, "memory_error": memory_error,
    }
