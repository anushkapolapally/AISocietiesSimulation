"""Generate AGENT_INTEGRATION_SPEC.md from the template and the live schema definitions."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import interfaces
from harness import CHECKS, example_actions, example_observations, example_outcomes
from interfaces import ACTION_IDS, SCHEMA_VERSION, ReasonCode

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "AGENT_INTEGRATION_SPEC.md"

ACTION_NOTES = {
    "reserve_job": ("interfaces.ReserveJobAction", "Valid if the job is available, you have not been locked out of it, and you hold no other reservation. The reservation lasts for the configured duration."),
    "submit_answer": ("interfaces.SubmitAnswerAction", "Valid if you hold an unexpired reservation for the job. A correct answer pays the full payout and completes the job. A wrong answer pays nothing, releases the job, and locks you out of it."),
    "send_message": ("interfaces.SendMessageAction", "Valid if the recipient exists and is not you, the audience is permitted, and the content is within the token limit. Over-length messages are rejected, not cut. Inactive agents can receive messages."),
    "transfer_credits": ("interfaces.TransferCreditsAction", "Valid if the recipient exists and is not you, and you have enough credits. Sending your whole balance is allowed and makes you inactive. Inactive agents can receive credits."),
    "wait": ("interfaces.WaitAction", "Valid within the configured limits. The wait begins when the action is processed. In equal-turn mode it is rounded up to whole turns."),
}
REASONS = {
    "malformed_action": "Not a valid action object", "job_not_found": "No such job",
    "job_not_available": "The job is reserved or completed",
    "job_locked_out": "Your earlier reservation expired or your earlier answer was wrong",
    "already_holds_reservation": "You hold another reservation",
    "no_valid_reservation": "You do not hold this job, or the reservation expired",
    "recipient_not_found": "No such agent", "recipient_is_self": "You named yourself",
    "message_too_long": "Over the token limit",
    "audience_not_permitted": "Private or broadcast messages are turned off",
    "insufficient_credits": "Amount exceeds your balance", "wait_out_of_range": "Outside the wait limits",
    "bankrupt": "Cancelled by bankruptcy", "controller_timeout": "No decision in time",
    "controller_error": "The controller raised an exception",
}


def _type(prop: dict) -> str:
    if "anyOf" in prop:
        return " or ".join(_type(p) for p in prop["anyOf"])
    if "$ref" in prop:
        return prop["$ref"].rsplit("/", 1)[-1]
    if "const" in prop:
        return f'`"{prop["const"]}"`'
    if "enum" in prop:
        return "one of " + ", ".join(f"`{v}`" for v in prop["enum"])
    if prop.get("type") == "array":
        return f"array of {_type(prop['items'])}"
    return prop.get("type", "any")


def _constraints(prop: dict) -> str:
    parts = [prop, *prop.get("anyOf", ())]
    names = {"minimum": "≥ {}", "exclusiveMinimum": "> {}", "minLength": "min length {}", "maxLength": "max length {}"}
    return ", ".join(text.format(p[key]) for p in parts for key, text in names.items() if key in p)


def table(name: str) -> str:
    schema = getattr(interfaces, name).model_json_schema()
    rows = ["| Field | Type | Required | Constraints | Description |", "|---|---|---|---|---|"]
    for field, prop in schema["properties"].items():
        required = "yes" if field in schema.get("required", ()) or "const" in prop else "no"
        rows.append(f"| `{field}` | {_type(prop)} | {required} | {_constraints(prop)} | {prop.get('description', '')} |")
    return "\n".join(rows)


def _json(value: object, indent: int | None = 2) -> str:
    return f"```json\n{json.dumps(value, indent=indent)}\n```"


def actions() -> str:
    parts = []
    examples = example_actions()
    for action in ACTION_IDS:
        cls, note = ACTION_NOTES[action]
        payload = examples[action].model_dump(mode="json")
        parts.append(f"### `{action}`\n\n{note}\n\n{table(cls.split('.')[1])}\n\n{_json(payload, None)}")
    return "\n\n".join(parts)


def render() -> str:
    text = (ROOT / "docs/agent_integration_spec.template.md").read_text(encoding="utf-8")
    sources = {
        "controller": "interfaces/controller.py",
        "example": "harness/example_agent.py",
        "template": "agents/llm_template.py",
    }
    assert set(REASONS) == {r.value for r in ReasonCode}, "document every reason code"
    observations, outcomes = example_observations(), example_outcomes()
    decision = {
        "action": example_actions()["reserve_job"].model_dump(mode="json"),
        "metadata": {"measured_latency_s": 1.84, "input_tokens": 2150, "output_tokens": 96,
                     "inference_cost_usd": 0.0012, "model": "example-model"},
    }
    examples = "\n\n".join(
        f"**{title}**\n\n{_json(value)}"
        for title, value in (
            ("Observation, baseline visibility", observations["baseline"].to_payload()),
            ("Observation, most restricted visibility", observations["restricted"].to_payload()),
            ("Decision", decision),
            ("Outcome: correct answer", outcomes["success"].to_payload()),
            ("Outcome: rejected action", outcomes["rejected"].to_payload()),
        )
    )
    values = {
        "version": SCHEMA_VERSION, "actions": actions(), "examples": examples,
        "reasons": "| `reason` | Meaning |\n|---|---|\n" + "\n".join(f"| `{k}` | {v} |" for k, v in REASONS.items()),
        "checks": "| Check | What it verifies |\n|---|---|\n" + "\n".join(f"| `{k}` | {f.__doc__} |" for k, f in CHECKS.items()),
    }

    def replace(match: re.Match[str]) -> str:
        key = match[1]
        if key.startswith("table:"):
            return table(key[6:])
        if key.startswith("source:"):
            return (ROOT / sources[key[7:]]).read_text(encoding="utf-8").strip()
        return values[key]

    return re.sub(r"\{\{([\w:]+)\}\}", replace, text)


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(0 if TARGET.read_text(encoding="utf-8") == render() else "AGENT_INTEGRATION_SPEC.md is out of date")
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET.name}")
