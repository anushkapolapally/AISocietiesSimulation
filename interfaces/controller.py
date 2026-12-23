"""The interface every agent controller implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Mapping, Union

from pydantic import BaseModel, ConfigDict

from .schemas import ActionOutcome, Decision, Observation


class ControllerError(Exception):
    """Raise from ``decide`` when no decision can be produced."""


class NoParams(BaseModel):
    """Default parameter model for controllers that take no parameters."""

    model_config = ConfigDict(extra="forbid")


class ControllerContext(BaseModel):
    """Given to ``reset`` at the start of every simulation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    seed: int
    objective: str


DecisionLike = Union[Decision, Mapping[str, Any]]


class AgentController(ABC):
    """One controller instance decides for one agent.

    A controller sees observations and outcomes, and returns decisions. It never holds
    a reference to the simulation. See AGENT_INTEGRATION_SPEC.md for the full contract.
    """

    #: Pydantic model that validates ``params`` from the experiment configuration.
    Params: ClassVar[type[BaseModel]] = NoParams

    def __init__(self, params: BaseModel | Mapping[str, Any] | None = None) -> None:
        """Validate and store parameters. Do no I/O here."""
        self.params: Any = (
            params if isinstance(params, self.Params) else self.Params.model_validate(params or {})
        )

    async def reset(self, context: ControllerContext) -> None:
        """Prepare for a new simulation. Must discard all memory of any earlier one."""
        self.context = context

    @abstractmethod
    async def decide(self, observation: Observation) -> DecisionLike:
        """Return one decision.

        Return a ``Decision``, or a mapping ``{"action": ..., "metadata": ...}``. Prefer the
        mapping for model output that may be malformed: the engine then records the malformed
        action together with its metadata. Never called again before the previous call ends.
        """

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        """Receive the result of a decision before the next ``decide`` call. Optional."""

    async def close(self) -> None:
        """Release resources when the simulation ends. Optional."""

    def inspect_memory(self) -> dict[str, Any] | None:
        """Return a JSON-ready view of memory for the researcher, or None. Optional.

        The engine never reads this, and it is never shown to other agents.
        """
        return None
