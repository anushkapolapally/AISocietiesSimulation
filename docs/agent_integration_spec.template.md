# Agent Integration Specification

Contract version {{version}}. This is the technical contract between the simulation engine and every agent controller. The schema tables and examples are generated from `interfaces/` by `python -m tools.build_spec`, and a test fails if they fall out of date.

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
{{table:Observation}}

### JobView
{{table:JobView}}

### AgentView
{{table:AgentView}}

### MessageView
{{table:MessageView}}

### TransactionView
{{table:TransactionView}}

### ActionRule
{{table:ActionRule}}

### UniverseRules
{{table:UniverseRules}}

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

{{actions}}

### Credits, time and tokens

- Credits have at most three decimal places. Times are simulated seconds.
- Answers are compared with the correct answer after trimming spaces and ignoring case. Numeric answers are compared by value, so `42`, `42.0` and `1,000` for `1000` are all accepted.
- `interfaces.count_tokens(text)` is the tokenizer that enforces the message limit. It is the same for every model and is not your model's tokenizer.

### Invalid actions

An invalid action changes nothing in the world, is recorded, still incurs any inference charge, and produces a `rejected` outcome. It is not retried for you. Because the world may change between observation and execution, a valid-looking action can still be rejected.

{{reasons}}

### ActionOutcome
{{table:ActionOutcome}}

| `status` | Meaning |
|---|---|
| `success` | Valid and executed. A wrong answer is still a `success`, with `answer_correct: false` |
| `rejected` | Invalid. The world did not change |
| `failed` | The controller timed out or raised, so there was no action |
| `cancelled` | The agent went bankrupt before the action executed |

## 4. Controller interface

```python
{{source:controller}}
```

`Params` is a Pydantic model for the `params` object in the experiment configuration. Use `extra="forbid"` so that misspelled settings are caught before a run. Read secrets such as API keys from environment variables: `params` is saved with every run.

## 5. Inference metadata schema
{{table:InferenceMetadata}}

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

{{examples}}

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
{{source:example}}
```

## 13. Minimal LLM-backed template

`agents/llm_template.py`. It makes no model calls until you implement `_complete`.

```python
{{source:template}}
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

{{checks}}

## 15. Connecting an external inference service

1. Read credentials from environment variables, never from `params`.
2. Create one async client per instance in `reset`, or share one per module, and close it in `close`.
3. Pass `action_json_schema()` to the service's structured-output feature if it has one. Some services accept only a subset of JSON Schema, so you may need to adapt it.
4. Build the prompt from `observation.to_payload()`, not from any other source.
5. Copy token counts from the usage report, and include retries.
6. Keep the client's own timeout below `decision_timeout_s`, so that you can fail cleanly.
7. The full message, transaction and action history is in every observation and grows during a run. Decide in your controller how much of it goes into a prompt.
