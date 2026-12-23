"""Write a run to structured files, and read recorded decisions back."""

from __future__ import annotations

import csv
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from engine import DecisionRecord, Simulation
from engine.report import agent_row, summary
from engine.units import from_milli
from interfaces import SCHEMA_VERSION


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _jsonl(path: Path, rows: Iterable[Any]) -> None:
    with path.open("w", encoding="utf-8") as file:
        file.writelines(json.dumps(row) + "\n" for row in rows)


def _csv(path: Path, columns: list[str], rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, columns, extrasaction="ignore", restval="")
        writer.writeheader()
        writer.writerows(rows)


def export_run(sim: Simulation, folder: str | Path) -> Path:
    """Export configuration, events, decisions and tables. See docs/DATA.md."""
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(sim.config.model_dump_json(indent=2) + "\n", encoding="utf-8")
    _json(out / "summary.json", summary(sim))
    _json(out / "manifest.json", {
        "schema_version": SCHEMA_VERSION, "exported_at": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "seed": sim.config.experiment.seed,
        "job_stream": sim.job_stream_digest, "finished": sim.finished,
    })
    _jsonl(out / "events.jsonl", sim.log.events)
    _jsonl(out / "decisions.jsonl", (d.model_dump(mode="json") for d in sim.decisions))
    _csv(out / "agents.csv", ["agent_id", "group", "agent_type", "model_label", "status", "balance", "reservations",
                              "answers", "completed", "success_rate", "earned", "received", "spent"],
         map(agent_row, sim.world.agents.values()))
    _csv(out / "ledger.csv", ["time", "agent_id", "kind", "amount", "balance_after", "counterparty", "job_id", "shortfall"],
         sim.ledger.entries)
    _csv(out / "actions.csv", ["agent_id", "decision_id", "started_at", "completed_at", "action", "job_id", "answer",
                               "recipient_id", "amount", "duration", "status", "reason", "answer_correct", "reward",
                               "inference_charge", "detail"],
         ({**(o.action or {}), **{k: v for k, v in o.model_dump(mode="json").items() if k != "action"}}
          for a in sim.world.agents.values() for o in a.history))
    _csv(out / "inference.csv", ["agent_id", "decision_id", "sim_started", "official_latency_s", "inference_charge",
                                 "measured_latency_s", "simulated_latency_s", "engine_wall_s", "input_tokens",
                                 "output_tokens", "inference_cost_usd", "model", "failure"],
         ({**d.model_dump(mode="json", exclude={"metadata"}), **(d.metadata.model_dump() if d.metadata else {})}
          for d in sim.decisions))
    _csv(out / "jobs.csv", ["job_id", "difficulty", "payout", "release_time", "status", "completed_by", "completed_at",
                            "task", "correct_answer"],
         ({**vars(j), "payout": from_milli(j.payout), "release_time": from_milli(j.release_time),
           "completed_at": from_milli(j.completed_at) if j.completed_at is not None else ""}
          for j in sim.world.jobs.values()))
    _csv(out / "messages.csv", ["message_id", "timestamp", "sender_id", "recipient_id", "content"],
         (m.model_dump() for m in sim.world.messages))
    ids = list(sim.world.agents)
    _csv(out / "balances.csv", ["time", "active", *ids],
         ({"time": p["time"], "active": p["active"], **dict(zip(ids, p["balances"]))} for p in sim.series))
    return out


def load_decisions(folder: str | Path) -> dict[str, DecisionRecord]:
    lines = (Path(folder) / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
    records = (DecisionRecord.model_validate_json(line) for line in lines if line)
    return {record.decision_id: record for record in records}
