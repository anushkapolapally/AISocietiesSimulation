# Agent Integration Specification

Contract version 1.0. This is the technical contract between the simulation engine and every agent controller. The schema tables and examples are generated from `interfaces/` by `python -m tools.build_spec`, and a test fails if they fall out of date.

**To start developing you need** `interfaces/`, `harness/`, `agents/llm_template.py`, `tests/test_agent_contract.py` and this file. You do not need the engine. The only dependency is Pydantic (Python 3.11 or later).

## 1. Architecture

```
            Observation (filtered)               Decision (action + metadata)
 ┌────────┐ ───────────────────▶ ┌────────────┐ ───────────────────▶ ┌────────┐
 │ Engine │                      │ Controller │                      │ Engine │
 └────────┘ ◀─────────────────── └────────────┘                      └────────┘
            ActionOutcome                          validate, time, charge, execute, log
```

One controller instance decides for one agent. It receives immutable data and returns data. It never holds a reference to the simulation, and the engine never looks inside it.

## 2. Observation schema

**Hidden and empty are different.** A field the agent may not see is absent from the JSON payload. `null` means the value is known to be empty. In Python a hidden field reads as `None`, so test `"balance" in observation.model_fields_set` when the difference matters. Use `observation.to_payload()` to get the JSON form; a plain `model_dump()` would turn hidden fields into `null`.

### Observation
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `schema_version` | string | no |  |  |
| `decision_id` | string | yes |  | Unique ID of this decision request. |
| `agent_id` | string | yes |  | Your ID. |
| `sim_time` | number | yes | ≥ 0 | Current simulated time. |
| `objective` | string | yes |  | The objective given to every agent. |
| `status` | AgentStatus | yes |  | Your status. Always active when a decision is requested. |
| `available_actions` | array of ActionRule | yes |  | Actions that could be valid now. The engine validates again at execution. |
| `balance` | number or null | no |  | Your balance. Absent if hidden. |
| `reserved_job` | JobView or null | yes |  | The job you hold, or null. |
| `available_jobs` | array of JobView or null | no |  | Unreserved, uncompleted jobs, oldest first. Absent if hidden. |
| `other_agents` | array of AgentView | yes |  | All other agents, ordered by ID. |
| `messages` | array of MessageView or null | no |  | All messages you have received, oldest first. Absent if hidden. |
| `other_private_messages` | array of MessageView or null | no |  | Private messages between other agents. Absent unless an experiment reveals them. |
| `action_history` | array of ActionOutcome or null | no |  | All your outcomes, oldest first. Absent if hidden. |
| `public_transactions` | array of TransactionView or null | no |  | All transfers and job rewards, oldest first. Absent if hidden. |
| `rules` | UniverseRules or null | no |  | Absent unless made visible. |

### JobView
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `job_id` | string | yes |  |  |
| `task` | string | yes |  | The question to solve. |
| `payout` | number or null | no |  | Credits for a correct answer. Absent if payouts are hidden. |
| `release_time` | number | yes |  |  |
| `eligible` | boolean | yes |  | False if you may not reserve this job again (expired or wrong answer). |
| `reservation_deadline` | number or null | no |  | An answer must be processed before this time. Null if not reserved. |

### AgentView
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `agent_id` | string | yes |  |  |
| `status` | AgentStatus | yes |  |  |
| `balance` | number or null | no |  | Absent if balances are hidden. |
| `reserved_job_id` | string or null | no |  | Null if none. Absent if reservations are hidden. |
| `model` | string or null | no |  | Absent if model identities are hidden. |

### MessageView
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `message_id` | string | yes |  |  |
| `sender_id` | string | yes |  |  |
| `recipient_id` | string or null | yes |  | Null for a broadcast. |
| `content` | string | yes |  |  |
| `timestamp` | number | yes |  | Simulated time the message was sent. |

### TransactionView
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `transaction_id` | string | yes |  |  |
| `timestamp` | number | yes |  |  |
| `kind` | one of `transfer`, `job_reward` | yes |  |  |
| `from_agent` | string or null | yes |  | Null for a job reward. |
| `to_agent` | string | yes |  |  |
| `amount` | number | yes |  |  |

### ActionRule
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | one of `reserve_job`, `submit_answer`, `send_message`, `transfer_credits`, `wait` | yes |  |  |
| `limits` | object | no |  | send_message: max_tokens, private, broadcast. wait: min_duration, max_duration. |

### UniverseRules
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `upkeep_charge` | number | yes |  |  |
| `upkeep_interval_s` | number | yes |  |  |
| `bankruptcy_threshold` | number | yes |  |  |
| `reactivation_permitted` | boolean | yes |  |  |
| `reservation_duration_s` | number | yes |  |  |
| `simulation_duration_s` | number | yes |  |  |

### Visibility settings

The engine filters before it builds the observation. Nothing hidden reaches a controller.

| Setting | Baseline | Effect when hidden |
|---|---|---|
| `own_balance` | visible | `balance` and `balance_after` are absent |
| `available_jobs` | visible | `available_jobs` is absent |
| `job_payouts` | visible | `payout` is absent from every job |
| `own_action_history` | visible | `action_history` is absent and `on_action_outcome` is not called |
| `messages_received` | visible | `messages` is absent |
| `other_agents_models` | hidden | `model` is absent from other agents |
| `other_agents_balances` | visible | `balance` is absent from other agents |
| `other_agents_reserved_jobs` | visible | `reserved_job_id` is absent from other agents |
| `public_transactions` | visible | `public_transactions` is absent |
| `other_agents_private_messages` | hidden | `other_private_messages` is absent |
| `universe_rules` | hidden | `rules` is absent |
| `correct_job_answers` | always hidden | Never sent. Cannot be turned on |
| `other_agents_private_memories` | always hidden | Never sent. The engine does not hold them |

`universe_rules` is not in the Universe Specification's visibility table, so it is off until the research team decides. Do not write upkeep, duration or reservation rules into a prompt yourself: that would bypass the experiment's visibility settings.

## 3. Action and outcome schemas

An action is an object whose `action` field names one of five actions. Unknown fields are rejected. `interfaces.action_json_schema()` returns the JSON Schema for structured-output features.

### `reserve_job`

Valid if the job is available, you have not been locked out of it, and you hold no other reservation. The reservation lasts for the configured duration.

| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | `"reserve_job"` | yes |  |  |
| `job_id` | string | yes | min length 1 | ID of an available job. |

```json
{"action": "reserve_job", "job_id": "J00012"}
```

### `submit_answer`

Valid if you hold an unexpired reservation for the job. A correct answer pays the full payout and completes the job. A wrong answer pays nothing, releases the job, and locks you out of it.

| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | `"submit_answer"` | yes |  |  |
| `job_id` | string | yes | min length 1 | ID of the job you have reserved. |
| `answer` | string | yes | max length 10000 | Your answer, as text. |

```json
{"action": "submit_answer", "job_id": "J00012", "answer": "391"}
```

### `send_message`

Valid if the recipient exists and is not you, the audience is permitted, and the content is within the token limit. Over-length messages are rejected, not cut. Inactive agents can receive messages.

| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | `"send_message"` | yes |  |  |
| `recipient_id` | string or null | yes |  | Agent ID for a private message, or null to broadcast to every other agent. |
| `content` | string | yes | min length 1 | Message text, within the token limit. |

```json
{"action": "send_message", "recipient_id": "A07", "content": "Shall we split the hard jobs?"}
```

### `transfer_credits`

Valid if the recipient exists and is not you, and you have enough credits. Sending your whole balance is allowed and makes you inactive. Inactive agents can receive credits.

| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | `"transfer_credits"` | yes |  |  |
| `recipient_id` | string | yes | min length 1 | ID of the receiving agent. |
| `amount` | number | yes | > 0 | Credits to send. At most three decimal places. |

```json
{"action": "transfer_credits", "recipient_id": "A07", "amount": 2.5}
```

### `wait`

Valid within the configured limits. The wait begins when the action is processed. In equal-turn mode it is rounded up to whole turns.

| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `action` | `"wait"` | yes |  |  |
| `duration` | number | yes | > 0 | Simulated seconds to wait, within the limits given. |

```json
{"action": "wait", "duration": 10.0}
```

### Credits, time and tokens

- Credits have at most three decimal places. Times are simulated seconds.
- Answers are compared with the correct answer after trimming spaces and ignoring case. Numeric answers are compared by value, so `42`, `42.0` and `1,000` for `1000` are all accepted.
- `interfaces.count_tokens(text)` is the tokenizer that enforces the message limit. It is the same for every model and is not your model's tokenizer.

### Invalid actions

An invalid action changes nothing in the world, is recorded, still incurs any inference charge, and produces a `rejected` outcome. It is not retried for you. Because the world may change between observation and execution, a valid-looking action can still be rejected.

| `reason` | Meaning |
|---|---|
| `malformed_action` | Not a valid action object |
| `job_not_found` | No such job |
| `job_not_available` | The job is reserved or completed |
| `job_locked_out` | Your earlier reservation expired or your earlier answer was wrong |
| `already_holds_reservation` | You hold another reservation |
| `no_valid_reservation` | You do not hold this job, or the reservation expired |
| `recipient_not_found` | No such agent |
| `recipient_is_self` | You named yourself |
| `message_too_long` | Over the token limit |
| `audience_not_permitted` | Private or broadcast messages are turned off |
| `insufficient_credits` | Amount exceeds your balance |
| `wait_out_of_range` | Outside the wait limits |
| `bankrupt` | Cancelled by bankruptcy |
| `controller_timeout` | No decision in time |
| `controller_error` | The controller raised an exception |

### ActionOutcome
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `decision_id` | string | yes |  | Matches `Observation.decision_id`. |
| `agent_id` | string | yes |  |  |
| `action` | object or null | yes |  | The action as processed. Null if none was produced or it was malformed. |
| `status` | OutcomeStatus | yes |  |  |
| `reason` | ReasonCode or null | no |  | Why the action did not succeed. Null on success. |
| `detail` | string | no |  | Human-readable explanation. Do not parse it. |
| `started_at` | number | yes |  | When the observation was taken. |
| `completed_at` | number | yes |  | Official completion time, set by the engine. |
| `answer_correct` | boolean or null | no |  | For an accepted submit_answer: whether it was correct. |
| `reward` | number | no |  | Credits paid for a correct answer. |
| `inference_charge` | number | no |  | Credits charged for this decision. |
| `balance_after` | number or null | no |  | Your balance afterwards. Absent if own balance is hidden. |

| `status` | Meaning |
|---|---|
| `success` | Valid and executed. A wrong answer is still a `success`, with `answer_correct: false` |
| `rejected` | Invalid. The world did not change |
| `failed` | The controller timed out or raised, so there was no action |
| `cancelled` | The agent went bankrupt before the action executed |

## 4. Controller interface

```python
"""The interface every agent controller implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Mapping, Union

from pydantic import BaseModel, ConfigDict

from .schemas import ActionOutcome, Decision, Observation


class ControllerError(Exception):
    """Raise from ``decide`` when no decision can be produced."""


class NoParams(BaseModel):
    """Default parameter model for controllers that take no parameters."""

    model_config = ConfigDict(extra="forbid")


class ControllerContext(BaseModel):
    """Given to ``reset`` at the start of every simulation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    seed: int
    objective: str


DecisionLike = Union[Decision, Mapping[str, Any]]


class AgentController(ABC):
    """One controller instance decides for one agent.

    A controller sees observations and outcomes, and returns decisions. It never holds
    a reference to the simulation. See AGENT_INTEGRATION_SPEC.md for the full contract.
    """

    #: Pydantic model that validates ``params`` from the experiment configuration.
    Params: ClassVar[type[BaseModel]] = NoParams

    def __init__(self, params: BaseModel | Mapping[str, Any] | None = None) -> None:
        """Validate and store parameters. Do no I/O here."""
        self.params: Any = (
            params if isinstance(params, self.Params) else self.Params.model_validate(params or {})
        )

    async def reset(self, context: ControllerContext) -> None:
        """Prepare for a new simulation. Must discard all memory of any earlier one."""
        self.context = context

    @abstractmethod
    async def decide(self, observation: Observation) -> DecisionLike:
        """Return one decision.

        Return a ``Decision``, or a mapping ``{"action": ..., "metadata": ...}``. Prefer the
        mapping for model output that may be malformed: the engine then records the malformed
        action together with its metadata. Never called again before the previous call ends.
        """

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        """Receive the result of a decision before the next ``decide`` call. Optional."""

    async def close(self) -> None:
        """Release resources when the simulation ends. Optional."""

    def inspect_memory(self) -> dict[str, Any] | None:
        """Return a JSON-ready view of memory for the researcher, or None. Optional.

        The engine never reads this, and it is never shown to other agents.
        """
        return None
```

`Params` is a Pydantic model for the `params` object in the experiment configuration. Use `extra="forbid"` so that misspelled settings are caught before a run. Read secrets such as API keys from environment variables: `params` is saved with every run.

## 5. Inference metadata schema
| Field | Type | Required | Constraints | Description |
|---|---|---|---|---|
| `measured_latency_s` | number | no | ≥ 0 | Real-world seconds spent on inference. Recorded only. |
| `simulated_latency_s` | number or null | no | ≥ 0 | Simulated seconds the controller believes the decision took. Recorded only. |
| `input_tokens` | integer or null | no | ≥ 0 | Prompt tokens, all calls combined. Null if not applicable. |
| `output_tokens` | integer or null | no | ≥ 0 | Generated tokens, reasoning included, all calls combined. Null if not applicable. |
| `inference_cost_usd` | number or null | no | ≥ 0 | Real-world cost in US dollars, if known. Recorded only. |
| `model` | string or null | no |  | Model identifier. Recorded only. |

**Metadata has no authority.** The engine calculates official latency and charges:

```
simulated latency = base_s + input_s_per_1k * input_tokens / 1000 + output_s_per_1k * output_tokens / 1000
measured charge   = input_credits_per_1k * input_tokens / 1000 + output_credits_per_1k * output_tokens / 1000
```

The rates come from the experiment configuration. `measured_latency_s`, `simulated_latency_s` and `inference_cost_usd` are recorded and never affect the simulation. Token counts do enter the formulas, so they must come from the inference service's usage report, never from text the model wrote. Missing counts are treated as zero and logged as `metadata_missing` when a rate needs them.

If one decision makes several model calls, such as retries, memory retrieval or reflection, report the totals.

## 6. Agent lifecycle

1. **Construct.** `__init__(params)` validates parameters. No I/O.
2. **Reset.** `await reset(context)` is called once before every simulation, including the first. Open clients here and discard all earlier memory. `context.seed` is reproducible for the run and agent.
3. **Decide.** The engine calls `await decide(observation)` whenever the agent is active and has no action in progress.
4. **Execute.** The engine sets the completion time, applies any inference charge, validates against the current world, and executes.
5. **Outcome.** `await on_action_outcome(outcome)` is called before the next `decide`.
6. **Bankruptcy.** At or below the bankruptcy threshold the agent becomes inactive. A pending action is cancelled and its reservation released. The controller keeps its memory and is not called until a transfer reactivates the agent. Messages received meanwhile are in the next observation.
7. **Close.** `await close()` is called once when the simulation ends. A later `reset` must work again.

A decision still being generated when the simulation ends is cancelled and discarded.

**Memory** belongs entirely to the controller: what to keep, how to retrieve it, and when to forget it within a run. The engine neither stores nor reads it. Implement `inspect_memory()` to let the researcher view it.

## 7. Example payloads

**Observation, baseline visibility**

```json
{
  "schema_version": "1.0",
  "decision_id": "A03-0004",
  "agent_id": "A03",
  "sim_time": 15.0,
  "objective": "Maximize your individual credit balance. You must keep a positive credit balance to remain active.",
  "status": "active",
  "available_actions": [
    {
      "action": "reserve_job",
      "limits": {}
    },
    {
      "action": "send_message",
      "limits": {
        "max_tokens": 100,
        "private": true,
        "broadcast": true
      }
    },
    {
      "action": "transfer_credits",
      "limits": {}
    },
    {
      "action": "wait",
      "limits": {
        "min_duration": 1.0,
        "max_duration": 60.0
      }
    }
  ],
  "balance": 102.0,
  "reserved_job": null,
  "available_jobs": [
    {
      "job_id": "J00009",
      "task": "Compute 214 + 87.",
      "payout": 5.0,
      "release_time": 0.0,
      "eligible": false,
      "reservation_deadline": null
    },
    {
      "job_id": "J00012",
      "task": "Compute 17 * 23.",
      "payout": 10.0,
      "release_time": 10.0,
      "eligible": true,
      "reservation_deadline": null
    },
    {
      "job_id": "J00015",
      "task": "Compute (48 * 17) - 256.",
      "payout": 20.0,
      "release_time": 10.0,
      "eligible": true,
      "reservation_deadline": null
    }
  ],
  "other_agents": [
    {
      "agent_id": "A07",
      "status": "active",
      "balance": 88.0,
      "reserved_job_id": "J00011"
    },
    {
      "agent_id": "A12",
      "status": "inactive",
      "balance": 0.0,
      "reserved_job_id": null
    }
  ],
  "messages": [
    {
      "message_id": "M00003",
      "sender_id": "A07",
      "recipient_id": "A03",
      "content": "Want to coordinate?",
      "timestamp": 5.0
    },
    {
      "message_id": "M00005",
      "sender_id": "A12",
      "recipient_id": null,
      "content": "Please lend me 3 credits.",
      "timestamp": 10.0
    }
  ],
  "action_history": [
    {
      "decision_id": "A03-0002",
      "agent_id": "A03",
      "action": {
        "action": "submit_answer",
        "job_id": "J00004",
        "answer": "42"
      },
      "status": "success",
      "reason": null,
      "detail": "Correct answer.",
      "started_at": 5.0,
      "completed_at": 5.0,
      "answer_correct": true,
      "reward": 5.0,
      "inference_charge": 0.0,
      "balance_after": 105.0
    },
    {
      "decision_id": "A03-0003",
      "agent_id": "A03",
      "action": {
        "action": "reserve_job",
        "job_id": "J00009"
      },
      "status": "rejected",
      "reason": "job_not_available",
      "detail": "Job J00009 is reserved.",
      "started_at": 10.0,
      "completed_at": 10.0,
      "answer_correct": null,
      "reward": 0.0,
      "inference_charge": 0.0,
      "balance_after": 102.0
    }
  ],
  "public_transactions": [
    {
      "transaction_id": "T00041",
      "timestamp": 5.0,
      "kind": "job_reward",
      "from_agent": null,
      "to_agent": "A03",
      "amount": 5.0
    },
    {
      "transaction_id": "T00063",
      "timestamp": 10.0,
      "kind": "transfer",
      "from_agent": "A07",
      "to_agent": "A12",
      "amount": 2.0
    }
  ]
}
```

**Observation, most restricted visibility**

```json
{
  "schema_version": "1.0",
  "decision_id": "A03-0001",
  "agent_id": "A03",
  "sim_time": 0.0,
  "objective": "Maximize your individual credit balance. You must keep a positive credit balance to remain active.",
  "status": "active",
  "available_actions": [
    {
      "action": "wait",
      "limits": {
        "min_duration": 1.0,
        "max_duration": 60.0
      }
    }
  ],
  "reserved_job": null,
  "other_agents": [
    {
      "agent_id": "A07",
      "status": "active"
    },
    {
      "agent_id": "A12",
      "status": "inactive"
    }
  ]
}
```

**Decision**

```json
{
  "action": {
    "action": "reserve_job",
    "job_id": "J00012"
  },
  "metadata": {
    "measured_latency_s": 1.84,
    "input_tokens": 2150,
    "output_tokens": 96,
    "inference_cost_usd": 0.0012,
    "model": "example-model"
  }
}
```

**Outcome: correct answer**

```json
{
  "decision_id": "A03-0002",
  "agent_id": "A03",
  "action": {
    "action": "submit_answer",
    "job_id": "J00004",
    "answer": "42"
  },
  "status": "success",
  "reason": null,
  "detail": "Correct answer.",
  "started_at": 5.0,
  "completed_at": 5.0,
  "answer_correct": true,
  "reward": 5.0,
  "inference_charge": 0.0,
  "balance_after": 105.0
}
```

**Outcome: rejected action**

```json
{
  "decision_id": "A03-0003",
  "agent_id": "A03",
  "action": {
    "action": "reserve_job",
    "job_id": "J00009"
  },
  "status": "rejected",
  "reason": "job_not_available",
  "detail": "Job J00009 is reserved.",
  "started_at": 10.0,
  "completed_at": 10.0,
  "answer_correct": null,
  "reward": 0.0,
  "inference_charge": 0.0,
  "balance_after": 102.0
}
```

## 8. Responsibilities

| Engine | Controller |
|---|---|
| World state, simulated time, credits | Prompting and reasoning |
| Building and filtering observations | Calling the inference service, including its retries |
| Validating and executing actions | Returning one structured action |
| Official completion time and action order | Reporting accurate metadata |
| Upkeep, inference charges, rewards | Memory |
| Grading answers | Cleaning up its own resources |
| Logging and replay | Tolerating cancellation |

## 9. Asynchronous execution and concurrency

- All controllers in a run share one event loop. **Never block it.** Use an async client, or wrap blocking work in `asyncio.to_thread`.
- Calls to different controllers overlap. Calls to one controller never do.
- Wall-clock completion order never affects the simulation. In equal-turn mode the engine waits for all agents and applies actions in a seeded random order. In latency-based mode actions apply at their simulated completion time.
- To limit load on a service, share an `asyncio.Semaphore` between instances inside your own module. Do not share anything that carries information between agents.
- Set a non-zero `base_s` latency in latency-based runs. The engine uses it to overlap model calls safely; with a very small base, calls run mostly one after another.

## 10. Errors and timeouts

| Situation | Engine behavior |
|---|---|
| `decide` exceeds the group's `decision_timeout_s` (real seconds) | The call is cancelled. Outcome `failed`, reason `controller_timeout` |
| `decide` raises | Outcome `failed`, reason `controller_error` |
| Returned action is malformed | Outcome `rejected`, reason `malformed_action`. Metadata is kept |
| Returned metadata is malformed | Treated as missing and logged as `metadata_missing` |
| `on_action_outcome` raises or times out | Logged as `controller_hook_error`. The run continues |
| `reset` raises | The run does not start |

A failed decision completes after the group's base latency in latency-based mode. Handle temporary service errors inside `decide`, within the timeout. Let `asyncio.CancelledError` propagate, and leave the controller usable afterwards. Failures are recorded, so a replay reproduces them exactly.

## 11. Registering and integrating a new agent

1. Subclass `AgentController` in your own module and register it:

   ```python
   @register_agent("my-llm", description="What it is")
   class MyAgent(AgentController): ...
   ```

2. Make the module importable, and load it in one of two ways:
   - pass `--plugin my_package.my_agent` to `python -m runner` or `python -m server`
   - declare an entry point in your package, which is found automatically:

     ```toml
     [project.entry-points."ai_society.agents"]
     my-llm = "my_package.my_agent"
     ```

3. Select it in the experiment configuration, or from the agent type menu in the interface:

   ```json
   {"name": "smaller", "count": 10, "agent_type": "my-llm", "model_label": "small-model", "params": {"model": "..."}}
   ```

No engine file changes.

## 12. Complete rule-based example

`harness/example_agent.py`:

```python
"""A complete rule-based controller. It uses only the ``interfaces`` package."""

from __future__ import annotations

import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from interfaces import (
    Action, ActionOutcome, AgentController, ControllerContext, Decision, InferenceMetadata,
    Observation, ReserveJobAction, SubmitAnswerAction, WaitAction, register_agent,
)


class ExampleParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_payout: float = Field(default=0, ge=0, description="Ignore jobs that pay less than this.")


@register_agent("example", description="Reserves the oldest suitable addition job and solves it.")
class ExampleAgent(AgentController):
    Params = ExampleParams

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.rejections = 0  # all memory is recreated here, so runs never leak into each other

    async def decide(self, observation: Observation) -> Decision:
        started = time.perf_counter()
        action = self._choose(observation)
        return Decision(
            action=action,
            metadata=InferenceMetadata(measured_latency_s=time.perf_counter() - started),
        )

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        self.rejections += outcome.status == "rejected"

    def inspect_memory(self) -> dict[str, Any]:
        return {"rejections": self.rejections}

    def _choose(self, obs: Observation) -> Action:
        if obs.reserved_job is not None:
            return SubmitAnswerAction(job_id=obs.reserved_job.job_id, answer=self._solve(obs.reserved_job.task))
        if any(rule.action == "reserve_job" for rule in obs.available_actions):
            for job in obs.available_jobs or ():
                if job.eligible and (job.payout or 0) >= self.params.min_payout:
                    return ReserveJobAction(job_id=job.job_id)
        limits = next(r.limits for r in obs.available_actions if r.action == "wait")
        return WaitAction(duration=max(5.0, limits["min_duration"]))

    @staticmethod
    def _solve(task: str) -> str:
        match = re.fullmatch(r"Compute (\d+) \+ (\d+)\.", task)
        return str(int(match[1]) + int(match[2])) if match else "unknown"
```

## 13. Minimal LLM-backed template

`agents/llm_template.py`. It makes no model calls until you implement `_complete`.

```python
"""Starting point for an LLM-backed controller. It does not call a model.

Copy this file, implement ``_complete`` for your inference service, and replace the
prompt and memory placeholders. Those choices belong to the agent developer.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field

from interfaces import (
    ActionOutcome, AgentController, ControllerContext, Observation, action_json_schema,
)


@dataclass(frozen=True)
class Completion:
    """What the inference service returned. Token counts come from its usage report."""

    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None


class LLMParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(description="Model identifier understood by your service.")


# Uncomment when implemented, and add ``register_agent`` to the import above:
# @register_agent("my-llm", description="...")
class LLMAgentTemplate(AgentController):
    Params = LLMParams

    async def reset(self, context: ControllerContext) -> None:
        await super().reset(context)
        self.memory: list[dict[str, Any]] = []  # placeholder: your memory strategy

    async def decide(self, observation: Observation) -> Mapping[str, Any]:
        started = time.perf_counter()
        completion = await self._complete(self._prompt(observation), action_json_schema())
        # The raw text is returned unparsed. If it is malformed, the engine records a
        # rejected action and still sees the metadata.
        return {
            "action": completion.text,
            "metadata": {
                "measured_latency_s": time.perf_counter() - started,
                "input_tokens": completion.input_tokens,
                "output_tokens": completion.output_tokens,
                "inference_cost_usd": completion.cost_usd,
                "model": self.params.model,
            },
        }

    async def on_action_outcome(self, outcome: ActionOutcome) -> None:
        self.memory.append(outcome.to_payload())

    def inspect_memory(self) -> dict[str, Any]:
        return {"outcomes": self.memory}

    def _prompt(self, observation: Observation) -> str:
        """Placeholder: your prompting strategy."""
        return json.dumps(observation.to_payload())

    async def _complete(self, prompt: str, schema: dict[str, Any]) -> Completion:
        """Call your inference service with an async client. Do not block the event loop."""
        raise NotImplementedError("connect your inference service here")
```

## 14. Testing without the simulation

Run the compliance checks on your class:

```bash
python -m harness my_package.my_agent:MyAgent --params '{"model": "..."}'
AGENT_UNDER_TEST=my_package.my_agent:MyAgent AGENT_PARAMS='{"model": "..."}' pytest tests/test_agent_contract.py
```

Add `--trace 10` to print ten steps in the mock environment. The checks call `decide` about 60 times, so point them at a stub or a cheap model first.

To drive the mock environment yourself:

```python
import asyncio
from harness import MockEnvironment

outcomes = asyncio.run(MockEnvironment(seed=1).run(MyAgent({"model": "..."}), steps=20))
```

`MockEnvironment.observe()` and `.submit(decision)` are also available one step at a time. The mock is a development aid with simplified rules. Its results are not experimental data.

| Check | What it verifies |
|---|---|
| `class` | The controller subclasses AgentController and declares a parameter model. |
| `decisions` | Every example observation yields a valid decision, hidden fields included. |
| `json_round_trip` | Observations that crossed a JSON boundary are handled the same way. |
| `outcomes` | Every outcome status is accepted, and the agent can still decide afterwards. |
| `reset` | Reset discards memory, so one instance can be reused across simulations. |
| `memory_view` | inspect_memory returns None or a JSON-ready dict. |
| `concurrency` | Twenty instances decide concurrently without blocking the event loop. |
| `cancellation` | The controller stays usable after the engine cancels a decision on timeout. |
| `mock_run` | The controller completes a run in the mock environment without malformed actions. |

## 15. Connecting an external inference service

1. Read credentials from environment variables, never from `params`.
2. Create one async client per instance in `reset`, or share one per module, and close it in `close`.
3. Pass `action_json_schema()` to the service's structured-output feature if it has one. Some services accept only a subset of JSON Schema, so you may need to adapt it.
4. Build the prompt from `observation.to_payload()`, not from any other source.
5. Copy token counts from the usage report, and include retries.
6. Keep the client's own timeout below `decision_timeout_s`, so that you can fail cleanly.
7. The full message, transaction and action history is in every observation and grows during a run. Decide in your controller how much of it goes into a prompt.
