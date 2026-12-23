"""Append-only event log.

Events hold simulated time only. Real-world timings live with the decision records, so the
event logs of two runs with the same inputs are identical.
"""

from __future__ import annotations

from typing import Any

from .units import from_milli


class EventLog:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def add(self, time: int, kind: str, agent_id: str | None = None, /, **data: Any) -> None:
        self.events.append(
            {"seq": len(self.events) + 1, "time": from_milli(time), "type": kind, "agent_id": agent_id, **data}
        )
