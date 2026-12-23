"""Authoritative world state. Only the engine holds references to these objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import AgentGroup
from interfaces import ActionOutcome, AgentStatus, MessageView, Observation, TransactionView


@dataclass
class Job:
    job_id: str
    task: str
    correct_answer: str
    payout: int
    difficulty: str
    release_time: int
    status: str = "available"  # available, reserved, completed ("expired" is unused: see docs)
    reserved_by: str | None = None
    reservation_deadline: int | None = None
    completed_by: str | None = None
    completed_at: int | None = None
    locked_out: set[str] = field(default_factory=set)


@dataclass
class AgentState:
    agent_id: str
    group: AgentGroup
    balance: int
    status: AgentStatus = AgentStatus.ACTIVE
    reserved_job: Job | None = None
    #: What the agent is doing: None, "deciding", an action ID, or "wait".
    current_action: str | None = None
    #: Increases whenever the current action ends, so stale scheduled events can be ignored.
    generation: int = 0
    pending_action: dict[str, Any] | None = None
    action_started: int = 0
    decision_count: int = 0
    inbox: list[MessageView] = field(default_factory=list)
    history: list[ActionOutcome] = field(default_factory=list)
    last_observation: Observation | None = None
    earned: int = 0  # job rewards
    received: int = 0  # transfers in
    spent: int = 0  # upkeep, inference and transfers out
    reservations: int = 0
    answers: int = 0
    completed: int = 0

    @property
    def active(self) -> bool:
        return self.status is AgentStatus.ACTIVE


@dataclass
class World:
    agents: dict[str, AgentState]
    now: int = 0
    jobs: dict[str, Job] = field(default_factory=dict)
    open_jobs: dict[str, Job] = field(default_factory=dict)  # available or reserved
    messages: list[MessageView] = field(default_factory=list)
    transactions: list[TransactionView] = field(default_factory=list)  # public ones
