"""Shared contract between the simulation engine and agent controllers.

This package depends only on Pydantic. It never imports the engine, so an agent
developer can install and import it alone.
"""

from .controller import AgentController, ControllerContext, ControllerError, NoParams
from .registry import (
    AgentRegistration,
    AgentRegistry,
    UnknownAgentTypeError,
    default_registry,
    load_plugins,
    register_agent,
)
from .schemas import (
    ACTION_ADAPTER,
    ACTION_IDS,
    SCHEMA_VERSION,
    Action,
    ActionOutcome,
    ActionRule,
    AgentStatus,
    AgentView,
    Decision,
    InferenceMetadata,
    JobView,
    MessageView,
    Observation,
    OutcomeStatus,
    ReasonCode,
    ReserveJobAction,
    SendMessageAction,
    SubmitAnswerAction,
    TransactionView,
    TransferCreditsAction,
    UniverseRules,
    WaitAction,
    action_json_schema,
    parse_action,
)
from .tokens import count_tokens

__all__ = [
    "ACTION_ADAPTER", "ACTION_IDS", "SCHEMA_VERSION", "Action", "ActionOutcome", "ActionRule",
    "AgentController", "AgentRegistration", "AgentRegistry", "AgentStatus", "AgentView",
    "ControllerContext", "ControllerError", "Decision", "InferenceMetadata", "JobView",
    "MessageView", "NoParams", "Observation", "OutcomeStatus", "ReasonCode", "ReserveJobAction",
    "SendMessageAction", "SubmitAnswerAction", "TransactionView", "TransferCreditsAction",
    "UniverseRules", "UnknownAgentTypeError", "WaitAction", "action_json_schema", "count_tokens",
    "default_registry", "load_plugins", "parse_action", "register_agent",
]
