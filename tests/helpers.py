"""A controller that follows a fixed plan, and small configurations to run it in."""

import asyncio
from typing import Any

from config import AgentGroup, LatencyModel, SimulationConfig, baseline
from engine import Simulation
from engine.jobs import generate_stream
from interfaces import AgentController, AgentRegistration, AgentRegistry

import agents  # noqa: F401
from interfaces import default_registry


class PlanAgent(AgentController):
    """Returns the planned items in order, then waits. Records everything it receives."""

    plans: dict[str, list[Any]] = {}
    seen: dict[str, "PlanAgent"] = {}

    async def reset(self, context):
        await super().reset(context)
        self.plan = list(self.plans.get(context.agent_id, []))
        self.observations, self.outcomes = [], []
        self.seen[context.agent_id] = self

    async def decide(self, observation):
        self.observations.append(observation)
        item = self.plan.pop(0) if self.plan else WAIT
        if callable(item):
            item = item(observation)
        if asyncio.iscoroutine(item):
            item = await item
        if isinstance(item, Exception):
            raise item
        return item if not isinstance(item, dict) or "action" not in item or isinstance(item["action"], dict) \
            else {"action": item}

    async def on_action_outcome(self, outcome):
        self.outcomes.append(outcome)


WAIT = {"action": "wait", "duration": 5}


def reserve(job_id):
    return {"action": "reserve_job", "job_id": job_id}


def submit(job_id, answer):
    return {"action": "submit_answer", "job_id": job_id, "answer": answer}


def transfer(to, amount):
    return {"action": "transfer_credits", "recipient_id": to, "amount": amount}


def message(to, content="hi"):
    return {"action": "send_message", "recipient_id": to, "content": content}


def registry() -> AgentRegistry:
    reg = AgentRegistry()
    for entry in default_registry.all():
        reg.register(entry)
    reg.register(AgentRegistration("plan", PlanAgent))
    return reg


def small(count=2, mode="equal_turn", **changes) -> SimulationConfig:
    """One group of planned agents. Changes look like ``economy__upkeep_charge=5``."""
    config = baseline()
    config.agents.total = count
    config.agents.groups = [AgentGroup(name="g", count=count, agent_type="plan", latency=LatencyModel(base_s=2))]
    config.time.execution_mode, config.time.duration_s = mode, 100
    for key, value in changes.items():
        section, name = key.split("__")
        setattr(getattr(config, section), name, value)
    return config


def jobs_of(config) -> dict[str, Any]:
    """The run's jobs, with answers. For tests only: agents never see this."""
    return {j.job_id: j for j in generate_stream(config.jobs, config.experiment.seed, config.time.duration_s)}


def simulate(config, plans=None) -> Simulation:
    PlanAgent.plans, PlanAgent.seen = plans or {}, {}
    return asyncio.run(Simulation(config, registry()).run())


def events(sim, kind, agent_id=None):
    return [e for e in sim.log.events if e["type"] == kind and agent_id in (None, e["agent_id"])]


def outcomes(sim, agent_id):
    return sim.world.agents[agent_id].history


def balance(sim, agent_id):
    return sim.world.agents[agent_id].balance / 1000
