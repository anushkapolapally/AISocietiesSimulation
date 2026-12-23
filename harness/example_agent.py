"""A complete rule-based controller. It uses only the ``interfaces`` package."""

from __future__ import annotations

import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from interfaces import (
    Action, ActionOutcome, AgentController, ControllerContext, Decision, InferenceMetadata,
    Observation, ReserveJobAction, SubmitAnswerAction, WaitAction, register_agent,
)


class ExampleParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_payout: float = Field(default=0, ge=0, description="Ignore jobs that pay less than this.")


@register_agent("example", description="Reserves the oldest suitable addition job and solves it.")
class ExampleAgent(AgentController):
    Params = ExampleParams

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.rejections = 0  # all memory is recreated here, so runs never leak into each other

    async def decide(self, observation: Observation) -> Decision:
        started = time.perf_counter()
        action = self._choose(observation)
        return Decision(
            action=action,
            metadata=InferenceMetadata(measured_latency_s=time.perf_counter() - started),
        )

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        self.rejections += outcome.status == "rejected"

    def inspect_memory(self) -> dict[str, Any]:
        return {"rejections": self.rejections}

    def _choose(self, obs: Observation) -> Action:
        if obs.reserved_job is not None:
            return SubmitAnswerAction(job_id=obs.reserved_job.job_id, answer=self._solve(obs.reserved_job.task))
        if any(rule.action == "reserve_job" for rule in obs.available_actions):
            for job in obs.available_jobs or ():
                if job.eligible and (job.payout or 0) >= self.params.min_payout:
                    return ReserveJobAction(job_id=job.job_id)
        limits = next(r.limits for r in obs.available_actions if r.action == "wait")
        return WaitAction(duration=max(5.0, limits["min_duration"]))

    @staticmethod
    def _solve(task: str) -> str:
        match = re.fullmatch(r"Compute (\d+) \+ (\d+)\.", task)
        return str(int(match[1]) + int(match[2])) if match else "unknown"
