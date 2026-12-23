"""Builds the filtered observation for one agent. The only path from world state to agents."""

from __future__ import annotations

from typing import Any

from config import SimulationConfig
from interfaces import (
    SCHEMA_VERSION, ActionRule, AgentView, JobView, Observation, UniverseRules,
)

from .units import from_milli
from .world import AgentState, Job, World


class ObservationBuilder:
    def __init__(self, config: SimulationConfig, world: World) -> None:
        self._config, self._world, self._see = config, world, config.visibility
        self._job_views: dict[tuple[str, bool], JobView] = {}
        comm, time, economy = config.communication, config.time, config.economy
        self._message_rule = ActionRule(action="send_message", limits={
            "max_tokens": comm.token_limit, "private": comm.allow_private, "broadcast": comm.allow_broadcast})
        self._wait_rule = ActionRule(action="wait", limits={
            "min_duration": time.wait_min_s, "max_duration": time.wait_max_s})
        self._rules = UniverseRules(
            upkeep_charge=economy.upkeep_charge, upkeep_interval_s=economy.upkeep_interval_s,
            bankruptcy_threshold=economy.bankruptcy_threshold,
            reactivation_permitted=economy.reactivation_permitted,
            reservation_duration_s=config.jobs.reservation_duration_s, simulation_duration_s=time.duration_s,
        )

    def build(self, agent: AgentState, decision_id: str) -> Observation:
        see, world = self._see, self._world
        fields: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION, "decision_id": decision_id, "agent_id": agent.agent_id,
            "sim_time": from_milli(world.now), "objective": self._config.agents.objective,
            "status": agent.status, "available_actions": self._actions(agent),
            "reserved_job": self._held(agent.reserved_job) if agent.reserved_job else None,
            "other_agents": tuple(self._other(o) for o in world.agents.values() if o is not agent),
        }
        # Hidden fields are never set, so they are absent from the payload.
        if see.own_balance:
            fields["balance"] = from_milli(agent.balance)
        if see.available_jobs:
            fields["available_jobs"] = tuple(
                self._job(world.open_jobs[job_id], agent)
                for job_id in sorted(world.open_jobs) if world.open_jobs[job_id].status == "available"
            )
        if see.messages_received:
            fields["messages"] = tuple(agent.inbox)
        if see.other_agents_private_messages:
            fields["other_private_messages"] = tuple(
                m for m in world.messages
                if m.recipient_id is not None and agent.agent_id not in (m.sender_id, m.recipient_id)
            )
        if see.own_action_history:
            fields["action_history"] = tuple(agent.history)
        if see.public_transactions:
            fields["public_transactions"] = tuple(world.transactions)
        if see.universe_rules:
            fields["rules"] = self._rules
        # Every part is already validated, so skip revalidating the growing histories.
        return Observation.model_construct(**fields)

    def _actions(self, agent: AgentState) -> tuple[ActionRule, ...]:
        rules = []
        if agent.reserved_job:
            rules.append(ActionRule(action="submit_answer", limits={}))
        elif not self._see.available_jobs or any(
            job.status == "available" and agent.agent_id not in job.locked_out
            for job in self._world.open_jobs.values()
        ):
            rules.append(ActionRule(action="reserve_job", limits={}))
        if self._config.communication.allow_private or self._config.communication.allow_broadcast:
            rules.append(self._message_rule)
        return (*rules, ActionRule(action="transfer_credits", limits={}), self._wait_rule)

    def _job(self, job: Job, agent: AgentState) -> JobView:
        key = (job.job_id, agent.agent_id not in job.locked_out)
        if key not in self._job_views:
            self._job_views[key] = JobView(**self._job_fields(job), eligible=key[1], reservation_deadline=None)
        return self._job_views[key]

    def _held(self, job: Job) -> JobView:
        return JobView(**self._job_fields(job), eligible=True,
                       reservation_deadline=from_milli(job.reservation_deadline or 0))

    def _job_fields(self, job: Job) -> dict[str, Any]:
        fields = {"job_id": job.job_id, "task": job.task, "release_time": from_milli(job.release_time)}
        if self._see.job_payouts:
            fields["payout"] = from_milli(job.payout)
        return fields

    def _other(self, other: AgentState) -> AgentView:
        fields: dict[str, Any] = {"agent_id": other.agent_id, "status": other.status}
        if self._see.other_agents_balances:
            fields["balance"] = from_milli(other.balance)
        if self._see.other_agents_reserved_jobs:
            fields["reserved_job_id"] = other.reserved_job.job_id if other.reserved_job else None
        if self._see.other_agents_models:
            fields["model"] = other.group.model_label
        return AgentView(**fields)
