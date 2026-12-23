"""Pilot runs with scripted agents, for judging whether the economy is well calibrated.

Writes docs/PILOT_RESULTS.md. It reports only; it never changes the baseline.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
from statistics import mean

import agents  # noqa: F401
from config import baseline
from engine.report import summary
from runner import run_experiment

SEEDS = range(1, 6)
MODES, STRATEGIES, ACCURACIES = ("equal_turn", "latency"), ("greedy", "conservative", "random"), (0.5, 0.65, 0.8, 1.0)


def pilot(case: tuple[str, str, float, int]) -> dict:
    mode, strategy, accuracy, seed = case
    config = baseline()
    config.time.execution_mode, config.experiment.seed = mode, seed
    for group in config.agents.groups:
        group.agent_type, group.params = strategy, {"accuracy": accuracy}
    sim = run_experiment(config)
    row = summary(sim)
    attempts = row["failure_reasons"].get("job_not_available", 0)
    reserved = sum(a.reservations for a in sim.world.agents.values())
    return {"final": row["total_credits"], "active": row["active_agents"], "gini": row["gini"] or 0,
            "completed": row["jobs_completed"] / row["jobs_released"], "lost": attempts / max(1, attempts + reserved)}


def main() -> None:
    cases = list(product(MODES, STRATEGIES, ACCURACIES, SEEDS))
    with ProcessPoolExecutor() as pool:
        results = dict(zip(cases, pool.map(pilot, cases)))
    lines = [
        "# Pilot results", "",
        "Baseline configuration with 20 identical scripted agents and no inference charges. Each row is the mean of "
        f"{len(SEEDS)} seeds. Latency-based runs use the 2 s placeholder latency. Regenerate with `python -m tools.pilot`.", "",
        "See the calibration findings in `docs/DECISIONS.md` for speed comparisons. The economy starts with 2,000 credits, so a lower final total means the population is running down its savings.", "",
        "| Mode | Strategy | Accuracy | Final credits | Active at end | Jobs completed | Reservation attempts lost to another agent | Gini |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for mode, strategy, accuracy in product(MODES, STRATEGIES, ACCURACIES):
        rows = [results[mode, strategy, accuracy, seed] for seed in SEEDS]
        m = {key: mean(r[key] for r in rows) for key in rows[0]}
        lines.append(f"| {mode} | {strategy} | {accuracy:.0%} | {m['final']:,.0f} | {m['active']:.1f} / 20 | "
                     f"{m['completed']:.0%} | {m['lost']:.0%} | {m['gini']:.2f} |")
    path = Path(__file__).resolve().parent.parent / "docs/PILOT_RESULTS.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[7:]))


if __name__ == "__main__":
    main()
