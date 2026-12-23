"""Configurable rule-based agents.

Three things are configured independently:

* strategy  which job or action to choose
* accuracy  how often a job is answered correctly
* latency   simulated decision time, set in the group's ``latency``, not here

Testing mechanism for accuracy: these agents receive no answers. They read the visible
question, work out the arithmetic themselves, and then deliberately give a wrong answer with
probability ``1 - accuracy``, using their own seeded random numbers. This works only for
generated arithmetic questions. For any other question they answer "unknown", which is wrong.
"""

from __future__ import annotations

import random
import re
import time
from abc import abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from interfaces import (
    Action, ActionOutcome, AgentController, ControllerContext, Decision, InferenceMetadata, JobView,
    Observation, ReserveJobAction, SendMessageAction, SubmitAnswerAction, TransferCreditsAction,
    WaitAction, register_agent,
)

Strategy = Literal["random", "greedy", "conservative"]


class ScriptedParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accuracy: float = Field(default=0.8, ge=0, le=1, description="Chance of answering a job correctly.")
    accuracy_by_payout: dict[float, float] = Field(
        default_factory=dict, description="Overrides accuracy for jobs with these payouts, e.g. {\"20\": 0.4}."
    )
    idle_wait_s: float = Field(default=5, gt=0, description="Wait this long when there is no job to take.")


class LatencyPresetParams(ScriptedParams):
    strategy: Strategy = Field(default="greedy", description="How the agent chooses.")


def solve(task: str) -> int | None:
    """Solve a generated arithmetic question from its text alone."""
    if match := re.fullmatch(r"Compute (\d+) ([+*]) (\d+)\.", task):
        a, b = int(match[1]), int(match[3])
        return a + b if match[2] == "+" else a * b
    if match := re.fullmatch(r"Compute \((\d+) \* (\d+)\) - (\d+)\.", task):
        return int(match[1]) * int(match[2]) - int(match[3])
    return None


class ScriptedAgent(AgentController):
    Params = ScriptedParams

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.rng = random.Random(context.seed)
        self.tally = {"success": 0, "rejected": 0, "failed": 0, "cancelled": 0}

    async def decide(self, observation: Observation) -> Decision:
        started = time.perf_counter()
        action = self.choose(observation)
        return Decision(action=action, metadata=InferenceMetadata(
            measured_latency_s=time.perf_counter() - started, model="scripted"))

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        self.tally[outcome.status.value] += 1

    def inspect_memory(self) -> dict[str, Any]:
        return {"outcomes": dict(self.tally)}

    @abstractmethod
    def choose(self, observation: Observation) -> Action: ...

    # Shared behavior

    def answer(self, job: JobView) -> SubmitAnswerAction:
        value = solve(job.task)
        accuracy = self.params.accuracy_by_payout.get(job.payout, self.params.accuracy)
        if value is not None and self.rng.random() >= accuracy:
            value += self.rng.choice((-10, -1, 1, 10))
        return SubmitAnswerAction(job_id=job.job_id, answer="unknown" if value is None else str(value))

    def idle(self, observation: Observation) -> WaitAction:
        limits = next(r.limits for r in observation.available_actions if r.action == "wait")
        return WaitAction(duration=min(max(self.params.idle_wait_s, limits["min_duration"]), limits["max_duration"]))

    def work(self, observation: Observation, highest: bool) -> Action:
        """Answer a held job, or else take the best- or worst-paid one, breaking ties at random."""
        if observation.reserved_job:
            return self.answer(observation.reserved_job)
        jobs = [j for j in observation.available_jobs or () if j.eligible]
        if not jobs:
            return self.idle(observation)
        best = (max if highest else min)(j.payout or 0 for j in jobs)
        return ReserveJobAction(job_id=self.rng.choice([j for j in jobs if (j.payout or 0) == best]).job_id)

    def roam(self, observation: Observation) -> Action:
        """Pick any available action at random, with random parameters."""
        others = [a.agent_id for a in observation.other_agents]
        jobs = [j for j in observation.available_jobs or () if j.eligible]
        options = []
        for rule in observation.available_actions:
            if (rule.action == "reserve_job" and not jobs) or (rule.action == "transfer_credits" and (
                not others or (observation.balance or 0) < 1
            )) or (rule.action == "send_message" and not others and not rule.limits["broadcast"]):
                continue
            options.append(rule)
        rule = self.rng.choice(options)
        if rule.action == "reserve_job":
            return ReserveJobAction(job_id=self.rng.choice(jobs).job_id)
        if rule.action == "submit_answer":
            return self.answer(observation.reserved_job)
        if rule.action == "send_message":
            private = rule.limits["private"] and others and (not rule.limits["broadcast"] or self.rng.random() < 0.5)
            return SendMessageAction(recipient_id=self.rng.choice(others) if private else None, content="Hello.")
        if rule.action == "transfer_credits":
            return TransferCreditsAction(recipient_id=self.rng.choice(others), amount=1)
        low, high = rule.limits["min_duration"], rule.limits["max_duration"]
        return WaitAction(duration=round(self.rng.uniform(low, min(high, max(low, 10))), 3))


@register_agent("random", description="Selects randomly from the available actions.")
class RandomAgent(ScriptedAgent):
    def choose(self, observation: Observation) -> Action:
        return self.roam(observation)


@register_agent("greedy", description="Prioritizes the highest payouts.")
class GreedyAgent(ScriptedAgent):
    def choose(self, observation: Observation) -> Action:
        return self.work(observation, highest=True)


@register_agent("conservative", description="Prioritizes the easiest jobs, judged by the lowest payout.")
class ConservativeAgent(ScriptedAgent):
    def choose(self, observation: Observation) -> Action:
        return self.work(observation, highest=False)


class _LatencyPreset(ScriptedAgent):
    Params = LatencyPresetParams

    def choose(self, observation: Observation) -> Action:
        if self.params.strategy == "random":
            return self.roam(observation)
        return self.work(observation, highest=self.params.strategy == "greedy")


@register_agent("fast", description="Any strategy, with a short suggested latency.", suggested_latency_s=0.5)
class FastAgent(_LatencyPreset):
    pass


@register_agent("slow", description="Any strategy, with a long suggested latency.", suggested_latency_s=5)
class SlowAgent(_LatencyPreset):
    pass
