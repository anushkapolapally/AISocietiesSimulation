"""Run one experiment, a batch, or a replay."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Iterable

from config import SimulationConfig, load_config
from engine import Simulation
from engine.report import summary
from interfaces import AgentRegistry, default_registry

from .export import export_run, load_decisions


def run_experiment(
    config: SimulationConfig, out: str | Path | None = None, registry: AgentRegistry = default_registry
) -> Simulation:
    """Run to completion, and export if ``out`` is given."""
    sim = asyncio.run(Simulation(config, registry).run())
    if out is not None:
        export_run(sim, out)
    return sim


def replay_run(folder: str | Path, out: str | Path | None = None) -> Simulation:
    """Repeat a recorded run from its decisions and metadata. No controllers are called."""
    folder = Path(folder)
    sim = asyncio.run(Simulation(load_config(folder / "config.json"), replay=load_decisions(folder)).run())
    if out is not None:
        export_run(sim, out)
    return sim


def run_batch(
    configs: Iterable[SimulationConfig], seeds: Iterable[int], out: str | Path | None = None,
    registry: AgentRegistry = default_registry,
) -> list[dict]:
    """Run every configuration with every seed. Runs that share a seed share a job stream."""
    results, seeds = [], list(seeds)
    for config in configs:
        for seed in seeds:
            run = config.model_copy(deep=True)
            run.experiment.seed = seed
            folder = Path(out) / f"{run.experiment.name}-seed{seed}" if out is not None else None
            results.append(summary(run_experiment(run, folder, registry)))
    return results
