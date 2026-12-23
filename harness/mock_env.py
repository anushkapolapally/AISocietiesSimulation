"""A small stand-in world for developing one agent before, or without, the engine.

It produces schema-valid observations and plausible outcomes. It is not the simulation:
there is one other scripted agent, timing is a fixed five-second step, and results from it
are not experimental data.
"""

from __future__ import annotations

import random
from typing import Any, Mapping

from pydantic import ValidationError

from interfaces import (
    ActionOutcome, ActionRule, AgentController, AgentStatus, AgentView, ControllerContext, Decision,
    JobView, MessageView, Observation, OutcomeStatus, ReasonCode, TransactionView, count_tokens,
    parse_action,
)

from .examples import OBJECTIVE

STEP_S = 5.0
RESERVATION_S = 30.0
TOKEN_LIMIT = 100
WAIT_RANGE = (1.0, 60.0)


class MockEnvironment:
    AGENT_ID, OTHER_ID = "A01", "A02"

    def __init__(self, seed: int = 0, starting_balance: float = 100.0, upkeep: float = 3.0) -> None:
        self._rng = random.Random(seed)
        self.seed, self.upkeep = seed, upkeep
        self.time = 0.0
        self.balance, self.other_balance = starting_balance, 100.0
        self.jobs: dict[str, dict[str, Any]] = {}
        self.reserved: str | None = None
        self.deadline = 0.0
        self.locked_out: set[str] = set()
        self.history: list[ActionOutcome] = []
        self.messages: list[MessageView] = []
        self.transactions: list[TransactionView] = []
        self._decisions = 0
        self._release()

    @property
    def active(self) -> bool:
        return self.balance > 0

    def context(self) -> ControllerContext:
        return ControllerContext(agent_id=self.AGENT_ID, seed=self.seed, objective=OBJECTIVE)

    def observe(self) -> Observation:
        """The observation for the next decision."""
        actions = [ActionRule(action="submit_answer", limits={})] if self.reserved else []
        jobs = tuple(self._view(j) for j in self.jobs if j != self.reserved)
        if not self.reserved and any(j.eligible for j in jobs):
            actions.append(ActionRule(action="reserve_job", limits={}))
        actions += [
            ActionRule(action="send_message",
                       limits={"max_tokens": TOKEN_LIMIT, "private": True, "broadcast": True}),
            ActionRule(action="transfer_credits", limits={}),
            ActionRule(action="wait", limits={"min_duration": WAIT_RANGE[0], "max_duration": WAIT_RANGE[1]}),
        ]
        return Observation(
            schema_version="1.0", decision_id=f"{self.AGENT_ID}-{self._decisions + 1:04d}",
            agent_id=self.AGENT_ID, sim_time=self.time, objective=OBJECTIVE, status=AgentStatus.ACTIVE,
            available_actions=tuple(actions), balance=self.balance,
            reserved_job=self._view(self.reserved) if self.reserved else None, available_jobs=jobs,
            other_agents=(AgentView(agent_id=self.OTHER_ID, status=AgentStatus.ACTIVE,
                                    balance=self.other_balance, reserved_job_id=None),),
            messages=tuple(self.messages), action_history=tuple(self.history),
            public_transactions=tuple(self.transactions),
        )

    def submit(self, decision: Decision | Mapping[str, Any]) -> ActionOutcome:
        """Apply a decision, return its outcome, and move time forward."""
        self._decisions += 1
        started = self.time
        fields: dict[str, Any] = {"answer_correct": None, "reward": 0.0}
        payload, wait = None, 0.0
        raw = decision.action if isinstance(decision, Decision) else decision.get("action")
        try:
            action = parse_action(raw)
            payload = action.model_dump()
            reason, wait = self._apply(action, fields)
        except ValidationError:
            reason = ReasonCode.MALFORMED_ACTION
        outcome = ActionOutcome(
            decision_id=f"{self.AGENT_ID}-{self._decisions:04d}", agent_id=self.AGENT_ID, action=payload,
            status=OutcomeStatus.REJECTED if reason else OutcomeStatus.SUCCESS, reason=reason,
            detail="", started_at=started, completed_at=started, inference_charge=0.0,
            balance_after=round(self.balance, 3), **fields,
        )
        self.history.append(outcome)
        self._advance(max(STEP_S, wait))
        return outcome

    async def run(self, controller: AgentController, steps: int = 20) -> list[ActionOutcome]:
        """Drive a controller through its full lifecycle."""
        await controller.reset(self.context())
        try:
            for _ in range(steps):
                if not self.active:
                    break
                await controller.on_action_outcome(self.submit(await controller.decide(self.observe())))
        finally:
            await controller.close()
        return self.history

    # ------------------------------------------------------------------ internals

    def _view(self, job_id: str) -> JobView:
        job = self.jobs[job_id]
        return JobView(
            job_id=job_id, task=job["task"], payout=job["payout"], release_time=job["released"],
            eligible=job_id not in self.locked_out,
            reservation_deadline=self.deadline if job_id == self.reserved else None,
        )

    def _release(self) -> None:
        for payout, high in ((5.0, 50), (10.0, 500), (20.0, 5000)):
            a, b = self._rng.randint(2, high), self._rng.randint(2, high)
            number = len(self.jobs) + getattr(self, "_done", 0) + 1
            self.jobs[f"J{number:05d}"] = {
                "task": f"Compute {a} + {b}.", "answer": str(a + b), "payout": payout, "released": self.time,
            }

    def _apply(self, action: Any, fields: dict[str, Any]) -> tuple[ReasonCode | None, float]:
        kind = action.action
        if kind == "reserve_job":
            if self.reserved:
                return ReasonCode.ALREADY_HOLDS_RESERVATION, 0
            if action.job_id not in self.jobs:
                return ReasonCode.JOB_NOT_FOUND, 0
            if action.job_id in self.locked_out:
                return ReasonCode.JOB_LOCKED_OUT, 0
            self.reserved, self.deadline = action.job_id, self.time + RESERVATION_S
        elif kind == "submit_answer":
            if action.job_id != self.reserved:
                return ReasonCode.NO_VALID_RESERVATION, 0
            job = self.jobs[self.reserved]
            fields["answer_correct"] = action.answer.strip() == job["answer"]
            if fields["answer_correct"]:
                fields["reward"] = job["payout"]
                self.balance += job["payout"]
                self._record("job_reward", None, self.AGENT_ID, job["payout"])
                del self.jobs[self.reserved]
                self._done = getattr(self, "_done", 0) + 1
            else:
                self.locked_out.add(self.reserved)
            self.reserved = None
        elif kind == "send_message":
            if count_tokens(action.content) > TOKEN_LIMIT:
                return ReasonCode.MESSAGE_TOO_LONG, 0
            if action.recipient_id == self.AGENT_ID:
                return ReasonCode.RECIPIENT_IS_SELF, 0
            if action.recipient_id not in (None, self.OTHER_ID):
                return ReasonCode.RECIPIENT_NOT_FOUND, 0
            self.messages.append(MessageView(
                message_id=f"M{len(self.messages) + 1:05d}", sender_id=self.OTHER_ID,
                recipient_id=self.AGENT_ID, content="Message received.", timestamp=self.time,
            ))
        elif kind == "transfer_credits":
            if action.recipient_id == self.AGENT_ID:
                return ReasonCode.RECIPIENT_IS_SELF, 0
            if action.recipient_id != self.OTHER_ID:
                return ReasonCode.RECIPIENT_NOT_FOUND, 0
            if action.amount > self.balance:
                return ReasonCode.INSUFFICIENT_CREDITS, 0
            self.balance = round(self.balance - action.amount, 3)
            self.other_balance = round(self.other_balance + action.amount, 3)
            self._record("transfer", self.AGENT_ID, self.OTHER_ID, action.amount)
        elif kind == "wait":
            if not WAIT_RANGE[0] <= action.duration <= WAIT_RANGE[1]:
                return ReasonCode.WAIT_OUT_OF_RANGE, 0
            return None, action.duration
        return None, 0

    def _record(self, kind: str, source: str | None, target: str, amount: float) -> None:
        self.transactions.append(TransactionView(
            transaction_id=f"T{len(self.transactions) + 1:05d}", timestamp=self.time, kind=kind,
            from_agent=source, to_agent=target, amount=amount,
        ))

    def _advance(self, seconds: float) -> None:
        before, self.time = self.time, self.time + seconds
        for _ in range(int(self.time // 10) - int(before // 10)):
            self.balance = max(0.0, round(self.balance - self.upkeep, 3))
            self._release()
        if self.reserved and self.time >= self.deadline:
            self.locked_out.add(self.reserved)
            self.reserved = None
