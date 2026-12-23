# AI Society

A multi-agent economic simulation with a separate engine, agent interface and visualization. It runs with rule-based agents today. LLM-backed agents plug in without engine changes.

## Install

Needs Python 3.11 or later. From this folder:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[ui,dev]"
```

To run experiments without the interface, `pip install -e .` is enough.

## Use the interface

```bash
python -m server
```

Open http://localhost:8000. Set your parameters, then choose **Start simulation**. Settings marked "Needs a decision" have no value agreed by the team yet. The server accepts connections only from this computer.

Playback speed changes only how fast you watch. It never changes simulated latency or results.

## Run from the command line

```bash
python -m runner run examples/baseline.json                      # one run, saved in results/
python -m runner run examples/*.json --seeds 1,2,3 --out results  # a batch
python -m runner replay results/baseline-seed1                   # repeat a recorded run and check it matches
python -m runner validate my_config.json
python -m runner agents                                          # list agent types
```

Or from Python:

```python
import agents                       # registers the rule-based agents
from config import baseline
from runner import run_experiment

config = baseline()
config.experiment.seed = 7
sim = run_experiment(config, out="results/my-run")
```

## Add an agent

Give `AGENT_INTEGRATION_SPEC.md` to the agent developer. Load a finished agent with `--plugin`:

```bash
python -m server --plugin my_package.my_agent
python -m runner --plugin my_package.my_agent run my_config.json
```

## Rule-based agents

| Type | Behavior |
|---|---|
| `random` | Any available action, at random |
| `greedy` | Highest payout first |
| `conservative` | Lowest payout first, as a sign of the easiest job |
| `fast`, `slow` | Any of the three strategies, with a suggested latency of 0.5 s or 5 s |
| `example` | The worked example from the integration spec. It solves addition only |
| `human` | A person chooses each action in the interface |

Strategy, accuracy (`params.accuracy`) and latency (the group's `latency`) are independent. These agents never receive answers: they work out the visible arithmetic question, then make deliberate mistakes at the configured rate. With your own question file they answer "unknown", so use them only with generated arithmetic.

## Your own questions

Set `jobs.question_source` to `file` and `jobs.question_file` to a JSON Lines file:

```json
{"task": "What is the capital of France?", "answer": "Paris", "difficulty": "easy"}
```

`difficulty` must match a difficulty in the configuration. Questions are never repeated within a run, so the baseline needs 500 easy, 300 medium and 200 hard questions. A replay needs the same file.

## Test

```bash
pytest
```

## Documentation

| File | Contents |
|---|---|
| `AGENT_INTEGRATION_SPEC.md` | Contract for the agent developer |
| `docs/DECISIONS.md` | Approved choices, choices that still need review, and open questions |
| `docs/ARCHITECTURE.md` | How the code is organized |
| `docs/DATA.md` | Exported files and reproducibility |
| `docs/PILOT_RESULTS.md` | Results of the scripted pilot runs |

After changing `interfaces/`, `harness/` or the spec template, run `python -m tools.build_spec`.
