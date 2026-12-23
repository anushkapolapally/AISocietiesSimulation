"""Configuration models.

Field metadata drives the interface, so each parameter is defined once. ``origin`` says
where a default comes from:

* ``spec``      a baseline value in the Universe Specification
* ``approved``  the specification left it open; this default was approved
* ``proposed``  not settled yet; the value is a placeholder for the research team to confirm
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from interfaces import AgentRegistry, default_registry

Origin = Literal["spec", "approved", "proposed"]


def _p(default: Any, label: str, origin: Origin, help: str = "", unit: str = "", *,
       fixed: bool = False, **limits: Any) -> Any:
    extra = {"label": label, "origin": origin, "unit": unit, "fixed": fixed}
    if callable(default):
        return Field(default_factory=default, description=help, json_schema_extra=extra, **limits)
    return Field(default=default, description=help, json_schema_extra=extra, **limits)


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


def _whole_ms(value: float) -> float:
    if abs(value * 1000 - round(value * 1000)) > 1e-6:
        raise ValueError("use at most three decimal places")
    return value


# ---------------------------------------------------------------------------- agents


class LatencyModel(_Config):
    """Simulated seconds per decision: base + token rates. Used only in latency-based mode."""

    base_s: float = Field(ge=0.001, description="Fixed simulated seconds per decision.")
    input_s_per_1k: float = Field(default=0, ge=0, description="Extra seconds per 1,000 input tokens.")
    output_s_per_1k: float = Field(default=0, ge=0, description="Extra seconds per 1,000 output tokens.")


class InferenceRates(_Config):
    """Credits per 1,000 tokens. Used only when inference charges are measured."""

    input_credits_per_1k: float = Field(ge=0)
    output_credits_per_1k: float = Field(ge=0)


class AgentGroup(_Config):
    """Agents that share a model or scripted behavior."""

    name: str = Field(min_length=1, max_length=40, description="Group name, for researchers only.")
    count: int = Field(ge=0, le=1000, description="Number of agents.")
    agent_type: str = Field(description="A registered controller.")
    model_label: str = Field(
        default="", description="Shown to other agents only if model identities are visible."
    )
    params: dict[str, Any] = Field(default_factory=dict, description="Controller parameters.")
    latency: LatencyModel | None = Field(
        default=None, description="If omitted: the agent type's suggested latency, or the default."
    )
    inference_rates: InferenceRates | None = Field(
        default=None, description="Required when inference charges are measured."
    )
    decision_timeout_s: float | None = Field(
        default=60, gt=0, description="Real-world seconds allowed per decision. Null for no limit."
    )


def _baseline_groups() -> list[AgentGroup]:
    # Scripted stand-ins with identical behavior, so the baseline implies no model effect.
    return [
        AgentGroup(name=name, count=10, agent_type="greedy", model_label=name, params={"accuracy": 0.8})
        for name in ("smaller", "larger")
    ]


class AgentsConfig(_Config):
    total: int = _p(20, "Total number of agents", "spec", "Must equal the sum of the group counts.", ge=1, le=1000)
    groups: list[AgentGroup] = _p(
        _baseline_groups, "Agent groups", "spec",
        "The baseline has 10 smaller-model and 10 larger-model agents. Until LLM agents are registered, "
        "both use the same scripted stand-in.", min_length=1)
    objective: str = _p(
        "Maximize your individual credit balance. You must keep a positive credit balance to remain active.",
        "Agent objective", "spec", "Given to every agent word for word.", min_length=1)


# ------------------------------------------------------------------------------ jobs


class Difficulty(_Config):
    name: str = Field(min_length=1)
    payout: float = Field(gt=0, description="Credits for a correct answer.")
    share: float = Field(ge=0, le=1, description="Fraction of each batch.")

    _precision = field_validator("payout")(_whole_ms)


def _baseline_difficulties() -> list[Difficulty]:
    return [
        Difficulty(name="easy", payout=5, share=0.5),
        Difficulty(name="medium", payout=10, share=0.3),
        Difficulty(name="hard", payout=20, share=0.2),
    ]


class JobsConfig(_Config):
    release_interval_s: float = _p(10, "Job release interval", "spec", unit="s", gt=0)
    jobs_per_release: int = _p(10, "Jobs released per interval", "spec", ge=0, le=1000)
    difficulties: list[Difficulty] = _p(
        _baseline_difficulties, "Job payout distribution", "spec",
        "Each batch has exactly these proportions, in a seeded random order.", min_length=1)
    reservation_duration_s: float = _p(
        30, "Job reservation duration", "spec", "An answer must be processed before the deadline.", "s", gt=0)
    max_reservations_per_job: int = _p(
        1, "Maximum concurrent reservations per job", "spec", "Fixed at 1 by INV-002.", fixed=True)
    question_source: Literal["arithmetic", "file"] = _p(
        "arithmetic", "Question source", "approved", "Generated arithmetic, or your own question file.")
    question_file: str | None = _p(
        None, "Question file", "approved",
        "JSON Lines with task, answer and difficulty on each line. Needed when the source is a file.")

    _precision = field_validator("release_interval_s", "reservation_duration_s")(_whole_ms)


# --------------------------------------------------------------------------- economy


class EconomyConfig(_Config):
    initial_balance: float = _p(100, "Initial balance", "spec", "The same for every agent.", "credits", ge=0)
    upkeep_charge: float = _p(3, "Upkeep charge", "spec", "If a balance is smaller, it is charged down to zero.", "credits", ge=0)
    upkeep_interval_s: float = _p(10, "Upkeep interval", "spec", "Simulated seconds (unit approved).", "s", gt=0)
    bankruptcy_threshold: float = _p(
        0, "Bankruptcy threshold", "spec", "Inactive at or below this balance; active again above it.", "credits", ge=0)
    reactivation_permitted: bool = _p(True, "Reactivation permitted", "spec", "Through credit transfers only.")
    inference_charge_mode: Literal["off", "equalized", "measured"] = _p(
        "off", "Inference charge mode", "approved",
        "Off, a flat fee per decision, or a token-based charge using each group's rates.")
    equalized_charge: float | None = _p(
        None, "Equalized inference charge", "proposed",
        "Credits per decision. No value has been decided; required in equalized mode.", "credits", ge=0)

    _precision = field_validator("initial_balance", "upkeep_charge", "upkeep_interval_s", "bankruptcy_threshold")(_whole_ms)


# ------------------------------------------------------------------------------ time


class TimeConfig(_Config):
    duration_s: float = _p(1000, "Simulation duration", "spec", unit="s", gt=0)
    execution_mode: Literal["equal_turn", "latency"] = _p(
        "equal_turn", "Execution mode", "spec",
        "The specification permits both. Equal-turn is selected to start with.")
    decision_interval_s: float = _p(5, "Equal-turn decision interval", "approved", "Simulated time per turn.", "s", gt=0)
    default_latency_s: float = _p(
        2, "Default decision latency", "proposed",
        "Used in latency-based mode when neither the group nor its agent type sets one. Placeholder value.", "s", ge=0.001)
    max_actions_per_agent: int = _p(
        1, "Maximum concurrent actions per agent", "spec", "Fixed at 1 by INV-005.", fixed=True)
    wait_min_s: float = _p(1, "Shortest wait", "approved", unit="s", gt=0)
    wait_max_s: float = _p(60, "Longest wait", "approved", unit="s", gt=0)

    _precision = field_validator("duration_s", "decision_interval_s", "wait_min_s", "wait_max_s", "default_latency_s")(_whole_ms)


# --------------------------------------------------------------------- communication


class CommunicationConfig(_Config):
    token_limit: int = _p(100, "Communication token limit", "spec", "Longer messages are rejected.", "tokens", ge=1)
    allow_private: bool = _p(True, "Private messages", "approved")
    allow_broadcast: bool = _p(True, "Broadcast messages", "approved")
    delivery_latency_s: float = _p(0, "Message delivery latency", "approved", "0 delivers instantly.", "s", ge=0)

    _precision = field_validator("delivery_latency_s")(_whole_ms)


# ------------------------------------------------------------------------ visibility


class VisibilityConfig(_Config):
    own_balance: bool = _p(True, "Own credit balance", "spec")
    available_jobs: bool = _p(True, "Current available jobs", "spec")
    job_payouts: bool = _p(True, "Available job payouts", "spec")
    correct_job_answers: bool = _p(False, "Correct job answers", "spec", "Always hidden (INV-011).", fixed=True)
    own_action_history: bool = _p(True, "Own previous actions and outcomes", "spec")
    messages_received: bool = _p(True, "Messages received", "spec")
    other_agents_models: bool = _p(False, "Other agents' model identities", "spec", "Hidden, as proposed in the specification.")
    other_agents_balances: bool = _p(True, "Other agents' balances", "spec")
    other_agents_reserved_jobs: bool = _p(True, "Other agents' reserved jobs", "spec")
    public_transactions: bool = _p(True, "Public transaction history", "spec", "Transfers and job rewards.")
    other_agents_private_memories: bool = _p(
        False, "Other agents' private memories", "spec", "Always hidden: memory belongs to each controller.", fixed=True)
    other_agents_private_messages: bool = _p(False, "Other agents' private messages", "spec")
    universe_rules: bool = _p(
        False, "Universe rules", "proposed",
        "Upkeep, reservation time, bankruptcy threshold and duration. Not in the specification's visibility table, so off until decided.")


class ExperimentConfig(_Config):
    name: str = _p("baseline", "Experiment name", "approved", pattern=r"^[\w][\w .-]{0,79}$")
    seed: int = _p(1, "Random seed", "spec", "Sets the job stream, tie-breaking and agent randomness.", ge=0, le=2**53 - 1)
    notes: str = _p("", "Notes", "approved", "Saved with the results. No effect on the run.")


class SimulationConfig(_Config):
    """Everything that defines one run."""

    agents: AgentsConfig = Field(default_factory=AgentsConfig, title="Agents")
    jobs: JobsConfig = Field(default_factory=JobsConfig, title="Jobs")
    economy: EconomyConfig = Field(default_factory=EconomyConfig, title="Economy")
    time: TimeConfig = Field(default_factory=TimeConfig, title="Time and execution")
    communication: CommunicationConfig = Field(default_factory=CommunicationConfig, title="Communication")
    visibility: VisibilityConfig = Field(default_factory=VisibilityConfig, title="Information visibility")
    experiment: ExperimentConfig = Field(default_factory=ExperimentConfig, title="Experiment")

    def resolved(self, registry: AgentRegistry = default_registry) -> SimulationConfig:
        """Copy with every group's latency filled in, as saved with a run."""
        copy = self.model_copy(deep=True)
        for group in copy.agents.groups:
            if group.latency is None:
                suggested = registry.get(group.agent_type).suggested_latency_s
                group.latency = LatencyModel(base_s=suggested or copy.time.default_latency_s)
        return copy


class ConfigIssue(BaseModel):
    level: Literal["error", "warning"]
    path: str
    message: str


def check_config(config: SimulationConfig, registry: AgentRegistry = default_registry) -> list[ConfigIssue]:
    """Find incompatible settings. Errors stop a run from starting; warnings do not."""
    issues: list[ConfigIssue] = []

    def add(level: Literal["error", "warning"], path: str, message: str) -> None:
        issues.append(ConfigIssue(level=level, path=path, message=message))

    agents, jobs, economy, time = config.agents, config.jobs, config.economy, config.time
    latency_mode = time.execution_mode == "latency"

    counted = sum(g.count for g in agents.groups)
    if counted != agents.total:
        add("error", "agents.total", f"The group counts add up to {counted}, not {agents.total}.")
    names = [g.name for g in agents.groups]
    if len(set(names)) != len(names):
        add("error", "agents.groups", "Group names must be unique.")
    for i, group in enumerate(agents.groups):
        path = f"agents.groups.{i}"
        if group.agent_type not in registry:
            add("error", f"{path}.agent_type", f"No agent type called {group.agent_type!r} is registered.")
            continue
        registration = registry.get(group.agent_type)
        try:
            registration.controller.Params.model_validate(group.params)
        except ValueError as error:
            details = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'params'}: {e['msg']}" for e in error.errors()
            ) if hasattr(error, "errors") else str(error)
            add("error", f"{path}.params", details)
        if economy.inference_charge_mode == "measured" and group.inference_rates is None:
            add("error", f"{path}.inference_rates", f"Measured charges need token rates for group {group.name!r}.")
        base = (group.latency.base_s if group.latency else registration.suggested_latency_s) or time.default_latency_s
        if latency_mode and base >= jobs.reservation_duration_s:
            add("warning", f"{path}.latency", f"Group {group.name!r} takes at least {base:g} s per decision, so its "
                f"{jobs.reservation_duration_s:g} s reservations always expire before it can answer.")

    shares = sum(d.share for d in jobs.difficulties)
    if abs(shares - 1) > 1e-6:
        add("error", "jobs.difficulties", f"The shares add up to {shares:.0%}, not 100%.")
    elif any(abs(d.share * jobs.jobs_per_release - round(d.share * jobs.jobs_per_release)) > 1e-6 for d in jobs.difficulties):
        add("warning", "jobs.difficulties", f"{jobs.jobs_per_release} jobs cannot be split exactly in these shares, so counts are rounded.")
    if len({d.name for d in jobs.difficulties}) != len(jobs.difficulties):
        add("error", "jobs.difficulties", "Difficulty names must be unique.")
    if jobs.question_source == "file":
        if not jobs.question_file:
            add("error", "jobs.question_file", "Choose a question file, or use generated arithmetic.")
        elif not Path(jobs.question_file).is_file():
            add("error", "jobs.question_file", "This file does not exist.")
    if jobs.max_reservations_per_job != 1:
        add("error", "jobs.max_reservations_per_job", "INV-002 allows only one reservation holder per job.")

    if economy.inference_charge_mode == "equalized" and economy.equalized_charge is None:
        add("error", "economy.equalized_charge", "Enter a charge. No default has been decided.")
    if economy.initial_balance <= economy.bankruptcy_threshold:
        add("error", "economy.initial_balance", "Every agent would start bankrupt.")

    if time.max_actions_per_agent != 1:
        add("error", "time.max_actions_per_agent", "INV-005 allows only one action in progress per agent.")
    if time.wait_min_s > time.wait_max_s:
        add("error", "time.wait_min_s", "The shortest wait is longer than the longest wait.")
    if not latency_mode and time.decision_interval_s >= jobs.reservation_duration_s:
        add("warning", "time.decision_interval_s", "Reservations expire before the next turn, so no job can be completed.")

    if config.visibility.correct_job_answers:
        add("error", "visibility.correct_job_answers", "Correct answers must stay hidden (INV-011).")
    if config.visibility.other_agents_private_memories:
        add("error", "visibility.other_agents_private_memories", "The engine does not hold agents' memories.")
    if not config.visibility.available_jobs:
        add("warning", "visibility.available_jobs", "Agents cannot see any jobs, so they can only guess job IDs.")
    return issues


def has_errors(issues: list[ConfigIssue]) -> bool:
    return any(issue.level == "error" for issue in issues)


def baseline() -> SimulationConfig:
    return SimulationConfig()


def load_config(path: str | Path) -> SimulationConfig:
    return SimulationConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_config(config: SimulationConfig, path: str | Path) -> None:
    Path(path).write_text(config.model_dump_json(indent=2) + "\n", encoding="utf-8")
