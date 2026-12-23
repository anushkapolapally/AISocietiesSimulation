"""Owns the one live simulation and its playback. Holds no simulation rules."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from config import SimulationConfig
from engine import Simulation
from engine.report import snapshot

logger = logging.getLogger(__name__)
TICK_S = 0.05


class Session:
    def __init__(self) -> None:
        self.sim: Simulation | None = None
        self.run_id = 0
        self.version = 0  # increases whenever the state may have changed
        self.playing = False
        self.speed: float | None = 20.0  # simulated seconds per real second; None is as fast as possible
        self.error: str | None = None
        self._steps = 0
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def status(self) -> str:
        if self.sim is None:
            return "empty"
        if self.error:
            return "failed"
        if self.sim.finished:
            return "finished"
        return "running" if self.playing else "paused"

    async def launch(self, config: SimulationConfig, play: bool = True) -> None:
        """Replace any current run. Raises ConfigurationError before touching it if invalid."""
        sim = Simulation(config)
        await self.stop()
        self.sim, self.error, self.playing, self._steps = sim, None, play, 0
        self.run_id += 1
        self.version += 1
        self._task = asyncio.create_task(self._play(sim))
        self._changed()

    async def restart(self) -> None:
        if self.sim is not None:
            await self.launch(self.sim.config)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def play(self, playing: bool) -> None:
        self.playing = playing
        self._changed()

    def step(self) -> None:
        """Pause, and advance to the next simulated instant."""
        self.playing = False
        self._steps += 1
        self._changed()

    def set_speed(self, speed: float | None) -> None:
        self.speed = speed
        self._changed()

    def _changed(self) -> None:
        self.version += 1
        self._wake.set()

    async def _play(self, sim: Simulation) -> None:
        try:
            await sim.start()
            while not sim.finished:
                if self._steps:
                    self._steps -= 1
                elif not await self._wait_until_due(sim):
                    continue
                await sim.step()
                self.version += 1
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("the run stopped")
            self.error = f"{type(error).__name__}: {error}"
        finally:
            await sim.close()
            self.version += 1

    async def _wait_until_due(self, sim: Simulation) -> bool:
        """Pace playback. False if a pause or a single step interrupted the wait."""
        target, position, last = sim.next_event_time or 0, sim.world.now / 1000, time.perf_counter()
        while True:
            if self._steps:
                return False
            if not self.playing:
                self._wake.clear()
                await self._wake.wait()
                return False
            if self.speed is None or position >= target:
                return True
            await asyncio.sleep(min(TICK_S, (target - position) / self.speed))
            now = time.perf_counter()
            position += (now - last) * (self.speed or 0)
            last = now

    @property
    def waiting(self) -> dict[str, str]:
        """Agents waiting for a person, with the decision each one is waiting for."""
        pending = {k: getattr(c, "pending", None) for k, c in self.sim.controllers.items()} if self.sim else {}
        return {agent_id: observation.decision_id for agent_id, observation in pending.items() if observation is not None}

    @property
    def revision(self) -> tuple[int, dict[str, str]]:
        """Changes whenever a viewer needs new state."""
        return self.version, self.waiting

    def state(self) -> dict[str, Any]:
        base = {"status": self.status, "run_id": self.run_id, "speed": self.speed, "error": self.error}
        if self.sim is None:
            return base
        config = self.sim.config
        return {
            **base, **snapshot(self.sim), "waiting_for_person": self.waiting, "name": config.experiment.name,
            "seed": config.experiment.seed, "mode": config.time.execution_mode,
            "groups": [{"name": g.name, "agent_type": g.agent_type, "model_label": g.model_label} for g in config.agents.groups],
        }
