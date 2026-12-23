"""A controller that waits for a person to choose each action."""

from __future__ import annotations

import asyncio
from typing import Any

from interfaces import (
    AgentController, ControllerContext, Decision, Observation, parse_action, register_agent,
)


@register_agent("human", description="A person chooses each action in the interface.", interactive=True)
class HumanController(AgentController):
    """The simulation waits for ``submit``. Set the group's decision_timeout_s to null for no limit."""

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.pending: Observation | None = None
        self._answer: asyncio.Future[Any] | None = None

    async def decide(self, observation: Observation) -> Decision:
        self.pending = observation
        self._answer = asyncio.get_running_loop().create_future()
        try:
            return Decision(action=await self._answer)
        finally:
            self.pending = self._answer = None

    def submit(self, action: Any) -> None:
        """Provide the person's action. Raises ``ValidationError`` if it is malformed."""
        parsed = parse_action(action)
        if self._answer is None or self._answer.done():
            raise RuntimeError("no decision is pending for this agent")
        self._answer.set_result(parsed)
