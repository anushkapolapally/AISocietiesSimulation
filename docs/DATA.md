# Exported data

Each run is one folder. The interface exports the same files as a zip archive. Times are simulated seconds and amounts are credits unless a name says otherwise.

| File | Contents |
|---|---|
| `config.json` | Complete configuration, with every group's latency filled in. Can be run again as it is |
| `manifest.json` | Seed, job stream fingerprint, schema version, and whether the run finished |
| `summary.json` | Totals, Gini coefficient, outcomes, and results by group |
| `events.jsonl` | Every event in order: simulated time, type, agent ID and details |
| `decisions.jsonl` | Every controller decision with its metadata. Used for replay |
| `agents.csv` | Final state of each agent |
| `balances.csv` | Balances over time, sampled up to about 200 times |
| `ledger.csv` | Every balance change, exactly |
| `actions.csv` | Every action attempt and outcome |
| `inference.csv` | Latency, tokens, charges and real-world cost of each decision |
| `jobs.csv` | Every released job, with its answer and result |
| `messages.csv` | Every message |

`earned` counts job rewards. `received` counts transfers from others. `spent` counts upkeep, inference charges and transfers to others. `success_rate` is correct answers divided by answers submitted.

Three latencies are kept apart. `official_latency_s` is simulated and set by the engine. `measured_latency_s` is real time reported by the controller. `engine_wall_s` is real time measured by the engine.

## Reproducibility

- The same configuration, seed and decisions give an identical `events.jsonl`. It contains no real-world times.
- Runs with the same seed, job settings and duration share a job stream, whatever the agents. Compare `job_stream` in `summary.json` to confirm.
- LLM output usually varies between runs. To reproduce an LLM run exactly, replay it: `python -m runner replay <folder>` uses the recorded decisions and metadata, and makes no model calls.
- Only finished runs can be replayed to the end. An export made partway through lacks the later decisions.
- Text in `messages.csv` and `actions.csv` comes from agents. Take care when opening it in a spreadsheet, which may treat text starting with `=` as a formula.
