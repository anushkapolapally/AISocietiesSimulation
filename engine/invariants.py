"""Checks of the universe invariants, run after every event.

The rest hold by construction and are covered by tests: INV-004 to INV-007 and INV-010 to INV-012.
"""

from .ledger import Ledger
from .world import World


class InvariantViolation(RuntimeError):
    """The engine reached a state the specification forbids. Always an engine bug."""


def check_invariants(world: World, ledger: Ledger, previous_time: int) -> None:
    if world.now < previous_time:
        raise InvariantViolation("INV-009: simulation time moved backward")
    total, holders = 0, 0
    for agent in world.agents.values():
        if agent.balance < 0:
            raise InvariantViolation(f"INV-001: {agent.agent_id} has a negative balance")
        total += agent.balance
        job = agent.reserved_job
        if job is not None:
            holders += 1
            if job.reserved_by != agent.agent_id or job.status != "reserved":
                raise InvariantViolation(f"INV-002: reservation of {job.job_id} is inconsistent")
        if not agent.active and (job is not None or agent.current_action is not None):
            raise InvariantViolation(f"INV-004: inactive agent {agent.agent_id} is still acting")
    if holders != sum(job.status == "reserved" for job in world.open_jobs.values()):
        raise InvariantViolation("INV-002: a job is reserved without a holder")
    if total != ledger.expected_total:
        raise InvariantViolation("INV-008: credits were created or destroyed outside the rules")
