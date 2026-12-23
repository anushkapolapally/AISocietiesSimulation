"""Registry that maps an ``agent_type`` name in a configuration to a controller class."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, Callable, Iterable, TypeVar

from .controller import AgentController

ENTRY_POINT_GROUP = "ai_society.agents"
C = TypeVar("C", bound=type[AgentController])


class UnknownAgentTypeError(KeyError):
    """The configuration names an agent type that is not registered."""

    def __str__(self) -> str:
        return str(self.args[0])


@dataclass(frozen=True)
class AgentRegistration:
    name: str
    controller: type[AgentController]
    description: str = ""
    #: Base latency used when a configuration sets none. The configuration always wins.
    suggested_latency_s: float | None = None
    #: True for controllers that wait for a person, so no timeout applies by default.
    interactive: bool = False

    def params_schema(self) -> dict[str, Any]:
        return self.controller.Params.model_json_schema()


class AgentRegistry:
    def __init__(self) -> None:
        self._entries: dict[str, AgentRegistration] = {}

    def register(self, registration: AgentRegistration) -> None:
        if not issubclass(registration.controller, AgentController):
            raise TypeError(f"{registration.controller!r} must subclass AgentController")
        existing = self._entries.get(registration.name)
        if existing and existing.controller is not registration.controller:
            raise ValueError(f"agent type {registration.name!r} is already registered")
        self._entries[registration.name] = registration

    def get(self, name: str) -> AgentRegistration:
        if name not in self._entries:
            known = ", ".join(sorted(self._entries)) or "none"
            raise UnknownAgentTypeError(f"unknown agent type {name!r}; registered types: {known}")
        return self._entries[name]

    def create(self, name: str, params: dict[str, Any] | None = None) -> AgentController:
        return self.get(name).controller(params)

    def __contains__(self, name: object) -> bool:
        return name in self._entries

    def all(self) -> list[AgentRegistration]:
        return [self._entries[name] for name in sorted(self._entries)]


default_registry = AgentRegistry()


def register_agent(
    name: str,
    *,
    description: str = "",
    suggested_latency_s: float | None = None,
    interactive: bool = False,
    registry: AgentRegistry = default_registry,
) -> Callable[[C], C]:
    """Class decorator that registers a controller under ``name``."""

    def decorate(cls: C) -> C:
        registry.register(
            AgentRegistration(name, cls, description, suggested_latency_s, interactive)
        )
        return cls

    return decorate


def load_plugins(modules: Iterable[str] = ()) -> None:
    """Import modules that register agents, then any installed ``ai_society.agents`` entry points."""
    for module in modules:
        importlib.import_module(module)
    for entry in entry_points(group=ENTRY_POINT_GROUP):
        entry.load()
