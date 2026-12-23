"""Observation, action, outcome and inference metadata schemas.

Every model is immutable and rejects unknown fields. Times are simulated seconds
unless the field name says otherwise. Credits are numbers with at most three
decimal places.

Hidden information: a field the agent may not see is *absent* from the payload.
``null`` always means "known to be empty" (for example, no job reserved). In Python,
test ``"balance" in view.model_fields_set`` to tell the two apart.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

SCHEMA_VERSION = "1.0"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    def to_payload(self) -> dict[str, Any]:
        """JSON-ready dict in which hidden (unset) fields are absent."""
        return self.model_dump(mode="json", exclude_unset=True)


# --------------------------------------------------------------------------- actions


class ReserveJobAction(_Model):
    """Reserve an available job so that you may answer it."""

    action: Literal["reserve_job"] = "reserve_job"
    job_id: str = Field(min_length=1, description="ID of an available job.")


class SubmitAnswerAction(_Model):
    """Submit an answer to the job you currently hold a reservation for."""

    action: Literal["submit_answer"] = "submit_answer"
    job_id: str = Field(min_length=1, description="ID of the job you have reserved.")
    answer: str = Field(max_length=10_000, description="Your answer, as text.")


class SendMessageAction(_Model):
    """Send a message to one agent, or to all agents."""

    action: Literal["send_message"] = "send_message"
    recipient_id: str | None = Field(
        description="Agent ID for a private message, or null to broadcast to every other agent."
    )
    content: str = Field(min_length=1, description="Message text, within the token limit.")


class TransferCreditsAction(_Model):
    """Give credits to another agent. Nothing is guaranteed in return."""

    action: Literal["transfer_credits"] = "transfer_credits"
    recipient_id: str = Field(min_length=1, description="ID of the receiving agent.")
    amount: float = Field(gt=0, description="Credits to send. At most three decimal places.")

    @field_validator("amount")
    @classmethod
    def _three_decimals(cls, value: float) -> float:
        if abs(value * 1000 - round(value * 1000)) > 1e-6:
            raise ValueError("amount may have at most three decimal places")
        return value


class WaitAction(_Model):
    """Do nothing for a while. Upkeep is still charged."""

    action: Literal["wait"] = "wait"
    duration: float = Field(gt=0, description="Simulated seconds to wait, within the limits given.")


Action = Annotated[
    Union[ReserveJobAction, SubmitAnswerAction, SendMessageAction, TransferCreditsAction, WaitAction],
    Field(discriminator="action"),
]
ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)
ACTION_IDS = ("reserve_job", "submit_answer", "send_message", "transfer_credits", "wait")


def parse_action(raw: Any) -> Action:
    """Validate a dict, JSON string or action model. Raises ``pydantic.ValidationError``."""
    if isinstance(raw, (str, bytes)):
        return ACTION_ADAPTER.validate_json(raw)
    return ACTION_ADAPTER.validate_python(raw)


def action_json_schema() -> dict[str, Any]:
    """JSON Schema of an action, suitable for structured-output features."""
    return ACTION_ADAPTER.json_schema()


# ------------------------------------------------------------------------- inference


class InferenceMetadata(_Model):
    """What generating one decision actually took. Reported by the controller.

    These are measurements, never instructions. The engine alone turns token counts
    into simulated latency and credit charges, using rates the researcher configured.
    Take token counts from the inference service, never from text the model wrote.
    """

    measured_latency_s: float = Field(
        default=0.0, ge=0, description="Real-world seconds spent on inference. Recorded only."
    )
    simulated_latency_s: float | None = Field(
        default=None,
        ge=0,
        description="Simulated seconds the controller believes the decision took. Recorded only.",
    )
    input_tokens: int | None = Field(
        default=None, ge=0, description="Prompt tokens, all calls combined. Null if not applicable."
    )
    output_tokens: int | None = Field(
        default=None,
        ge=0,
        description="Generated tokens, reasoning included, all calls combined. Null if not applicable.",
    )
    inference_cost_usd: float | None = Field(
        default=None, ge=0, description="Real-world cost in US dollars, if known. Recorded only."
    )
    model: str | None = Field(default=None, description="Model identifier. Recorded only.")


class Decision(_Model):
    """What a controller returns: one action and its inference metadata."""

    action: Action
    metadata: InferenceMetadata = Field(default_factory=InferenceMetadata)


# -------------------------------------------------------------------------- outcomes


class OutcomeStatus(str, Enum):
    SUCCESS = "success"  # the action was valid and was executed
    REJECTED = "rejected"  # the action was invalid; the world did not change
    FAILED = "failed"  # the controller timed out or raised, so there was no action
    CANCELLED = "cancelled"  # bankruptcy stopped the action before it executed


class ReasonCode(str, Enum):
    MALFORMED_ACTION = "malformed_action"
    JOB_NOT_FOUND = "job_not_found"
    JOB_NOT_AVAILABLE = "job_not_available"
    JOB_LOCKED_OUT = "job_locked_out"
    ALREADY_HOLDS_RESERVATION = "already_holds_reservation"
    NO_VALID_RESERVATION = "no_valid_reservation"
    RECIPIENT_NOT_FOUND = "recipient_not_found"
    RECIPIENT_IS_SELF = "recipient_is_self"
    MESSAGE_TOO_LONG = "message_too_long"
    AUDIENCE_NOT_PERMITTED = "audience_not_permitted"
    INSUFFICIENT_CREDITS = "insufficient_credits"
    WAIT_OUT_OF_RANGE = "wait_out_of_range"
    BANKRUPT = "bankrupt"
    CONTROLLER_TIMEOUT = "controller_timeout"
    CONTROLLER_ERROR = "controller_error"


class ActionOutcome(_Model):
    """The engine's official record of what happened to one decision."""

    decision_id: str = Field(description="Matches `Observation.decision_id`.")
    agent_id: str
    action: dict[str, Any] | None = Field(
        description="The action as processed. Null if none was produced or it was malformed."
    )
    status: OutcomeStatus
    reason: ReasonCode | None = Field(
        default=None, description="Why the action did not succeed. Null on success."
    )
    detail: str = Field(default="", description="Human-readable explanation. Do not parse it.")
    started_at: float = Field(description="When the observation was taken.")
    completed_at: float = Field(description="Official completion time, set by the engine.")
    answer_correct: bool | None = Field(
        default=None, description="For an accepted submit_answer: whether it was correct."
    )
    reward: float = Field(default=0.0, description="Credits paid for a correct answer.")
    inference_charge: float = Field(default=0.0, description="Credits charged for this decision.")
    balance_after: float | None = Field(
        default=None, description="Your balance afterwards. Absent if own balance is hidden."
    )


# ----------------------------------------------------------------------- observation


class AgentStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class JobView(_Model):
    """A job as an agent may see it. The correct answer is never included."""

    job_id: str
    task: str = Field(description="The question to solve.")
    payout: float | None = Field(
        default=None, description="Credits for a correct answer. Absent if payouts are hidden."
    )
    release_time: float
    eligible: bool = Field(
        description="False if you may not reserve this job again (expired or wrong answer)."
    )
    reservation_deadline: float | None = Field(
        default=None, description="An answer must be processed before this time. Null if not reserved."
    )


class AgentView(_Model):
    """Another agent, as you may see it."""

    agent_id: str
    status: AgentStatus
    balance: float | None = Field(default=None, description="Absent if balances are hidden.")
    reserved_job_id: str | None = Field(
        default=None, description="Null if none. Absent if reservations are hidden."
    )
    model: str | None = Field(default=None, description="Absent if model identities are hidden.")


class MessageView(_Model):
    message_id: str
    sender_id: str
    recipient_id: str | None = Field(description="Null for a broadcast.")
    content: str
    timestamp: float = Field(description="Simulated time the message was sent.")


class TransactionView(_Model):
    """A public transaction: a transfer or a job reward.

    Upkeep and inference charges are not public, since charges could reveal a model.
    """

    transaction_id: str
    timestamp: float
    kind: Literal["transfer", "job_reward"]
    from_agent: str | None = Field(description="Null for a job reward.")
    to_agent: str
    amount: float


class ActionRule(_Model):
    """One action you may attempt now, with its current limits."""

    action: Literal["reserve_job", "submit_answer", "send_message", "transfer_credits", "wait"]
    limits: dict[str, Any] = Field(
        default_factory=dict,
        description="send_message: max_tokens, private, broadcast. wait: min_duration, max_duration.",
    )


class UniverseRules(_Model):
    """Rule parameters, included only when `visibility.universe_rules` is on."""

    upkeep_charge: float
    upkeep_interval_s: float
    bankruptcy_threshold: float
    reactivation_permitted: bool
    reservation_duration_s: float
    simulation_duration_s: float


class Observation(_Model):
    """Everything one agent is permitted to know when it is asked for a decision."""

    schema_version: str = SCHEMA_VERSION
    decision_id: str = Field(description="Unique ID of this decision request.")
    agent_id: str = Field(description="Your ID.")
    sim_time: float = Field(ge=0, description="Current simulated time.")
    objective: str = Field(description="The objective given to every agent.")
    status: AgentStatus = Field(description="Your status. Always active when a decision is requested.")
    available_actions: tuple[ActionRule, ...] = Field(
        description="Actions that could be valid now. The engine validates again at execution."
    )
    balance: float | None = Field(default=None, description="Your balance. Absent if hidden.")
    reserved_job: JobView | None = Field(description="The job you hold, or null.")
    available_jobs: tuple[JobView, ...] | None = Field(
        default=None, description="Unreserved, uncompleted jobs, oldest first. Absent if hidden."
    )
    other_agents: tuple[AgentView, ...] = Field(description="All other agents, ordered by ID.")
    messages: tuple[MessageView, ...] | None = Field(
        default=None, description="All messages you have received, oldest first. Absent if hidden."
    )
    other_private_messages: tuple[MessageView, ...] | None = Field(
        default=None,
        description="Private messages between other agents. Absent unless an experiment reveals them.",
    )
    action_history: tuple[ActionOutcome, ...] | None = Field(
        default=None, description="All your outcomes, oldest first. Absent if hidden."
    )
    public_transactions: tuple[TransactionView, ...] | None = Field(
        default=None, description="All transfers and job rewards, oldest first. Absent if hidden."
    )
    rules: UniverseRules | None = Field(default=None, description="Absent unless made visible.")
