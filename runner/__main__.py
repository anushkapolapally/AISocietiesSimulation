"""Command line: ``python -m runner --help``."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import agents  # noqa: F401  registers the rule-based agents
from config import baseline, check_config, has_errors, load_config, save_config
from engine import ConfigurationError
from interfaces import default_registry, load_plugins

from .run import replay_run, run_batch

COLUMNS = ["name", "seed", "active_agents", "bankruptcies", "total_credits", "gini", "jobs_completed", "jobs_released", "decisions"]


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m runner", description="Run simulations without the interface.")
    parser.add_argument("--plugin", action="append", default=[], metavar="MODULE", help="import a module that registers agents")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run one or more configurations")
    run.add_argument("configs", nargs="+", type=Path)
    run.add_argument("--seeds", help="comma-separated; default: the seed in each configuration")
    run.add_argument("--out", type=Path, default=Path("results"))
    replay = commands.add_parser("replay", help="repeat a recorded run and check that it matches")
    replay.add_argument("folder", type=Path)
    replay.add_argument("--out", type=Path)
    validate = commands.add_parser("validate", help="check a configuration")
    validate.add_argument("config", type=Path)
    base = commands.add_parser("baseline", help="write the baseline configuration")
    base.add_argument("path", type=Path)
    commands.add_parser("agents", help="list registered agent types")
    args = parser.parse_args()
    sys.path.insert(0, os.getcwd())
    load_plugins(args.plugin)

    if args.command == "agents":
        for entry in default_registry.all():
            print(f"{entry.name:14} {entry.description}")
    elif args.command == "baseline":
        save_config(baseline(), args.path)
    elif args.command == "validate":
        issues = check_config(load_config(args.config))
        for issue in issues:
            print(f"{issue.level}: {issue.path}: {issue.message}")
        print("Not runnable." if has_errors(issues) else "Valid.")
        return int(has_errors(issues))
    elif args.command == "replay":
        sim = replay_run(args.folder, args.out)
        events = [json.loads(line) for line in (args.folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        same = events == json.loads(json.dumps(sim.log.events))
        print("The replay matches the recording exactly." if same else "The replay differs from the recording.")
        return int(not same)
    else:
        results = []
        for path in args.configs:
            config = load_config(path)
            seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else [config.experiment.seed]
            results += run_batch([config], seeds, args.out)
        with (args.out / "batch_summary.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(results)
        print("  ".join(COLUMNS))
        for row in results:
            print("  ".join(str(row[c]) for c in COLUMNS))
        print(f"Results saved in {args.out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ConfigurationError, ValueError, OSError) as error:
        raise SystemExit(f"error: {error}")
