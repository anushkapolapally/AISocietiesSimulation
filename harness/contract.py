"""Interface compliance checks for any controller.

Each check receives a zero-argument factory that returns a new controller, and raises
``ContractFailure`` if the contract is broken. Run them with pytest
(``tests/test_agent_contract.py``) or with ``python -m harness module:ClassName``.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import time
from typing import Any, Awaitable, Callable, Mapping

from pydantic import BaseModel, ValidationError

from interfaces import (
    ActionOutcome, AgentController, ControllerContext, Decision, InferenceMetadata, Observation,
    default_registry, parse_action,
)

from .examples import OBJECTIVE, example_observations, example_outcomes
from .mock_env import MockEnvironment

Factory = Callable[[], AgentController]
MAX_BLOCK_S = 0.5


class ContractFailure(AssertionError):
    """The controller does not satisfy the interface contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractFailure(message)


def _context(agent_id: str = "A03", seed: int = 7) -> ControllerContext:
    return ControllerContext(agent_id=agent_id, seed=seed, objective=OBJECTIVE)


async def _ready(factory: Factory, **kwargs: Any) -> AgentController:
    controller = factory()
    await controller.reset(_context(**kwargs))
    return controller


def _validate(result: Any, observation: Observation) -> None:
    _require(isinstance(result, (Decision, Mapping)), f"decide returned {type(result).__name__}")
    if isinstance(result, Decision):
        action = result.action
    else:
        _require(set(result) <= {"action", "metadata"}, "the mapping may only hold action and metadata")
        try:
            action = parse_action(result.get("action"))
            InferenceMetadata.model_validate(result.get("metadata") or {})
        except ValidationError as error:
            raise ContractFailure(f"invalid decision: {error}") from error
    allowed = {rule.action for rule in observation.available_actions}
    _require(action.action in allowed, f"{action.action!r} was not among the available actions {allowed}")


async def check_class(factory: Factory) -> None:
    """The controller subclasses AgentController and declares a parameter model."""
    controller = factory()
    _require(isinstance(controller, AgentController), "must subclass interfaces.AgentController")
    _require(issubclass(type(controller).Params, BaseModel), "Params must be a Pydantic model")
    json.dumps(type(controller).Params.model_json_schema())


async def check_decisions(factory: Factory) -> None:
    """Every example observation yields a valid decision, hidden fields included."""
    controller = await _ready(factory)
    for observation in example_observations().values():
        _validate(await controller.decide(observation), observation)
    await controller.close()


async def check_json_round_trip(factory: Factory) -> None:
    """Observations that crossed a JSON boundary are handled the same way."""
    controller = await _ready(factory)
    for observation in example_observations().values():
        copy = Observation.model_validate_json(json.dumps(observation.to_payload()))
        _require(copy.to_payload() == observation.to_payload(), "observation round trip changed data")
        _validate(await controller.decide(copy), copy)
    await controller.close()


async def check_outcomes(factory: Factory) -> None:
    """Every outcome status is accepted, and the agent can still decide afterwards."""
    controller = await _ready(factory)
    observation = example_observations()["baseline"]
    for outcome in example_outcomes().values():
        await controller.decide(observation)
        await controller.on_action_outcome(outcome)
    hidden = {k: v for k, v in example_outcomes()["success"].to_payload().items() if k != "balance_after"}
    await controller.on_action_outcome(ActionOutcome.model_validate(hidden))
    _validate(await controller.decide(observation), observation)
    await controller.close()


async def check_reset(factory: Factory) -> None:
    """Reset discards memory, so one instance can be reused across simulations."""
    controller = await _ready(factory)
    fresh = controller.inspect_memory()
    observation = example_observations()["baseline"]
    await controller.decide(observation)
    for outcome in example_outcomes().values():
        await controller.on_action_outcome(outcome)
    await controller.reset(_context())
    _require(controller.inspect_memory() == fresh, "memory survived reset()")
    await controller.close()


async def check_memory_view(factory: Factory) -> None:
    """inspect_memory returns None or a JSON-ready dict."""
    controller = await _ready(factory)
    await controller.decide(example_observations()["baseline"])
    memory = controller.inspect_memory()
    _require(memory is None or isinstance(memory, dict), "inspect_memory must return a dict or None")
    try:
        json.dumps(memory)
    except (TypeError, ValueError) as error:
        raise ContractFailure(f"inspect_memory is not JSON-ready: {error}") from error
    await controller.close()


async def check_concurrency(factory: Factory) -> None:
    """Twenty instances decide concurrently without blocking the event loop."""
    controllers = [await _ready(factory, agent_id=f"A{i:02d}", seed=i) for i in range(1, 21)]
    observation = example_observations()["baseline"]
    longest, running = 0.0, True

    async def heartbeat() -> None:
        nonlocal longest
        last = time.perf_counter()
        while running:
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            longest, last = max(longest, now - last), now

    monitor = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.01)
    results = await asyncio.gather(*(c.decide(observation) for c in controllers))
    running = False
    await monitor
    for result in results:
        _validate(result, observation)
    _require(longest < MAX_BLOCK_S, f"decide blocked the event loop for {longest:.2f} s; await I/O instead")
    await asyncio.gather(*(c.close() for c in controllers))


async def check_cancellation(factory: Factory) -> None:
    """The controller stays usable after the engine cancels a decision on timeout."""
    controller = await _ready(factory)
    observation = example_observations()["baseline"]
    task = asyncio.create_task(controller.decide(observation))
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await controller.on_action_outcome(example_outcomes()["failed"])
    _validate(await controller.decide(observation), observation)
    await controller.close()


async def check_mock_run(factory: Factory) -> None:
    """The controller completes a run in the mock environment without malformed actions."""
    outcomes = await MockEnvironment(seed=3).run(factory(), steps=25)
    _require(bool(outcomes), "no decisions were made")
    malformed = [o for o in outcomes if o.reason == "malformed_action"]
    _require(not malformed, f"{len(malformed)} malformed actions")


CHECKS: dict[str, Callable[[Factory], Awaitable[None]]] = {
    fn.__name__.removeprefix("check_"): fn
    for fn in (
        check_class, check_decisions, check_json_round_trip, check_outcomes, check_reset,
        check_memory_view, check_concurrency, check_cancellation, check_mock_run,
    )
}


def resolve_controller(target: str, params: Mapping[str, Any] | None = None) -> Factory:
    """Build a factory from ``module:ClassName`` or a registered agent type."""
    if ":" in target:
        module, _, name = target.partition(":")
        cls = getattr(importlib.import_module(module), name)
    else:
        cls = default_registry.get(target).controller
    return lambda: cls(dict(params or {}))


def run_contract_checks(factory: Factory) -> dict[str, str | None]:
    """Run every check. Maps each check name to None, or to a failure message."""
    results: dict[str, str | None] = {}
    for name, check in CHECKS.items():
        try:
            asyncio.run(check(factory))
            results[name] = None
        except Exception as error:  # a controller may fail in any way; report it and go on
            results[name] = f"{type(error).__name__}: {error}"
    return results
