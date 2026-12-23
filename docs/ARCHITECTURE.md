# Architecture

```
interfaces/   Schemas, AgentController, registry, message tokenizer. Pydantic only
harness/      Mock environment, example payloads, compliance checks, example agent
agents/       Rule-based agents, human controller, LLM template
config/       The one configuration model, its validation, and load and save
engine/       World state, events, economy, jobs, observations, invariants, reports
runner/       Command line, batches, export, replay
server/       Local web server and playback control
ui/           Browser interface in plain HTML, CSS and JavaScript, with no build step
tools/        Spec generator and pilot runs
tests/        Automated tests
```

## Dependencies

`interfaces` imports nothing else here. `harness`, `agents` and `config` may import `interfaces`. `engine` imports only `interfaces` and `config`. `runner` and `server` sit on top. A test enforces this.

## Engine

| Module | Responsibility |
|---|---|
| `simulation.py` | Event queue, both execution modes, controller calls, action execution |
| `ledger.py` | The only code that changes a balance. Records every change |
| `jobs.py` | Job stream and grading |
| `observation.py` | The only path from world state to an agent. Applies visibility settings |
| `invariants.py` | Checked after every event. A violation stops the run |
| `report.py` | Read-only researcher views. Never given to agents |
| `units.py` | Integer credits and milliseconds, and seeded random streams |

**One queue, two modes.** Upkeep, releases, expirations, charging, validation and execution are the same code in both modes. Equal-turn mode asks every eligible agent at each interval and applies the actions at once in seeded order. Latency-based mode schedules each action's completion.

**Real time cannot affect order.** In latency-based mode a decision starts immediately, but its completion time depends on tokens that are not yet known. It cannot complete earlier than its base latency, so the engine processes other events up to that point and then waits for the real answer. Model calls overlap, and the outcome does not depend on which finishes first.

**Randomness** is derived by hashing the seed with a purpose, such as the batch number or the agent and turn. Streams cannot disturb each other, so changing agents never changes the jobs.

**Controllers are isolated.** They receive frozen models and return data. Errors, timeouts and malformed output become recorded outcomes.

## Interface

`server/session.py` owns the live simulation and paces `Simulation.step()`. The browser receives snapshots over a WebSocket and sends only commands: start, pause, resume, step, restart, speed, and actions for human-controlled agents. The configuration form is built from the configuration model's schema, so a new setting appears in the interface automatically.

The server listens on this computer only and refuses requests from other websites.

## Extending

| To add | Change |
|---|---|
| An agent type | Your own module. See `AGENT_INTEGRATION_SPEC.md` |
| A setting | `config/model.py`, then the engine code that uses it |
| A visibility rule | `VisibilityConfig` and `ObservationBuilder` |
| An action | `interfaces/schemas.py`, a `_do_<action>` method in `engine/simulation.py`, and the notes in `tools/build_spec.py` |
| A job source | `engine/jobs.py` |
