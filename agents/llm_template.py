"""Starting point for an LLM-backed controller. It does not call a model.

Copy this file, implement ``_complete`` for your inference service, and replace the
prompt and memory placeholders. Those choices belong to the agent developer.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field

from interfaces import (
    ActionOutcome, AgentController, ControllerContext, Observation, action_json_schema,
)


@dataclass(frozen=True)
class Completion:
    """What the inference service returned. Token counts come from its usage report."""

    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None


class LLMParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(description="Model identifier understood by your service.")


# Uncomment when implemented, and add ``register_agent`` to the import above:
# @register_agent("my-llm", description="...")
class LLMAgentTemplate(AgentController):
    Params = LLMParams

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.memory: list[dict[str, Any]] = []  # placeholder: your memory strategy

    async def decide(self, observation: Observation) -> Mapping[str, Any]:
        started = time.perf_counter()
        completion = await self._complete(self._prompt(observation), action_json_schema())
        # The raw text is returned unparsed. If it is malformed, the engine records a
        # rejected action and still sees the metadata.
        return {
            "action": completion.text,
            "metadata": {
                "measured_latency_s": time.perf_counter() - started,
                "input_tokens": completion.input_tokens,
                "output_tokens": completion.output_tokens,
                "inference_cost_usd": completion.cost_usd,
                "model": self.params.model,
            },
        }

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        self.memory.append(outcome.to_payload())

    def inspect_memory(self) -> dict[str, Any]:
        return {"outcomes": self.memory}

    def _prompt(self, observation: Observation) -> str:
        """Placeholder: your prompting strategy."""
        return json.dumps(observation.to_payload())

    async def _complete(self, prompt: str, schema: dict[str, Any]) -> Completion:
        """Call your inference service with an async client. Do not block the event loop."""
        raise NotImplementedError("connect your inference service here")
