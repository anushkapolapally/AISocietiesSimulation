"""Every balance change goes through this class, which records it."""

from __future__ import annotations

from typing import Any

from interfaces import TransactionView

from .log import EventLog
from .units import from_milli
from .world import AgentState, Job, World


class Ledger:
    def __init__(self, world: World, log: EventLog) -> None:
        self._world, self._log = world, log
        self.entries: list[dict[str, Any]] = []
        self.initial = sum(a.balance for a in world.agents.values())
        self.created = 0  # job rewards
        self.destroyed = 0  # upkeep and inference
        for agent in world.agents.values():
            self._entry(agent, "initial", agent.balance)

    @property
    def expected_total(self) -> int:
        return self.initial + self.created - self.destroyed

    def _entry(self, agent: AgentState, kind: str, amount: int, **data: Any) -> None:
        entry = {
            "time": from_milli(self._world.now), "agent_id": agent.agent_id, "kind": kind,
            "amount": from_milli(amount), "balance_after": from_milli(agent.balance), **data,
        }
        self.entries.append(entry)
        self._log.add(self._world.now, "balance_change", agent.agent_id,
                      **{k: v for k, v in entry.items() if k not in ("time", "agent_id")})

    def _publish(self, kind: str, source: str | None, target: str, amount: int) -> None:
        self._world.transactions.append(TransactionView(
            transaction_id=f"T{len(self._world.transactions) + 1:05d}", timestamp=from_milli(self._world.now),
            kind=kind, from_agent=source, to_agent=target, amount=from_milli(amount),
        ))

    def charge(self, agent: AgentState, kind: str, amount: int) -> int:
        """Remove up to ``amount`` credits, never going below zero. Returns what was paid."""
        paid = min(amount, agent.balance)
        if amount == 0:
            return 0
        agent.balance -= paid
        agent.spent += paid
        self.destroyed += paid
        shortfall = {"shortfall": from_milli(amount - paid)} if paid < amount else {}
        self._entry(agent, kind, -paid, **shortfall)
        return paid

    def reward(self, agent: AgentState, job: Job) -> None:
        agent.balance += job.payout
        agent.earned += job.payout
        self.created += job.payout
        self._entry(agent, "job_reward", job.payout, job_id=job.job_id)
        self._publish("job_reward", None, agent.agent_id, job.payout)

    def transfer(self, sender: AgentState, recipient: AgentState, amount: int) -> None:
        sender.balance -= amount
        sender.spent += amount
        recipient.balance += amount
        recipient.received += amount
        self._entry(sender, "transfer_out", -amount, counterparty=recipient.agent_id)
        self._entry(recipient, "transfer_in", amount, counterparty=sender.agent_id)
        self._publish("transfer", sender.agent_id, recipient.agent_id, amount)
