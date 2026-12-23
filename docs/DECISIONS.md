# Design decisions

The Universe Specification leaves some rules open. This file records how each one is implemented.

## Needs a decision

| Question | Current state |
|---|---|
| Latency per agent group | Placeholder of 2 s for everyone. Latency-based results mean little until this is set |
| Equalized inference charge | No value. A run in this mode will not start without one |
| Token rates for measured charges | No values. A run in this mode will not start without them |
| May agents know the universe rules (upkeep, reservation time, duration)? | Hidden, because the specification's visibility table does not list them |

## Chosen during implementation: please review

| Question | Implementation |
|---|---|
| What is "public transaction history"? | Transfers and job rewards. Upkeep and inference charges are left out, since charges could reveal a model |
| Can balances reveal models anyway? | Yes, when charges are measured and other agents' balances are visible. Hide balances if this matters |
| How much history does an observation hold? | All of it. The agent controller decides how much to use in a prompt |
| Upkeep for inactive agents that still hold credits | Charged. This arises only if the bankruptcy threshold is above zero or reactivation is off |
| Charge for a timed-out or failed decision | The flat fee applies in equalized mode. In measured mode it is zero, since no tokens were reported |
| Reactivation when a balance was already above the threshold | Only a transfer can reactivate an agent |
| Baseline agents before LLMs exist | Both groups use the same `greedy` agent at 80% accuracy, so the baseline shows no model effect |
| Baseline execution mode | Equal-turn is selected. The specification permits both |
| Message cost | Not implemented. The specification lists no such expense in section 6 |

## Approved

| Question | Implementation |
|---|---|
| Equal-turn decision interval | 5 s |
| Wrong answers | The job is released at once, and that agent cannot reserve it again |
| Question text | Visible before a job is reserved |
| Latency | Base plus token rates for each group. Never wall-clock time |
| Inference charges | Off, equalized or measured. Off by default |
| Questions | Generated arithmetic at three levels, or a question file |
| Bankruptcy with work in progress | The action is cancelled and the reservation released, without a lockout |
| Limits of 1 fixed by INV-002 and INV-005 | Shown in the interface but not editable |
| Correct answers and private memories | Always hidden |
| Upkeep larger than the balance | Charged down to zero. The shortfall is logged |
| Bankruptcy threshold | Inactive at or below it, active above it |
| "Expired" job status | Unused. Jobs stay open until completed |
| Memory | Belongs to the controller, which may show it to the researcher |
| Group counts | Must add up to the total |
| Upkeep interval | Simulated seconds |
| First and last events | Jobs at 0 to 990 s, upkeep at 10 to 1000 s. Unfinished actions are discarded at the end |
| Simultaneous events | Reservation expirations, action completions, message deliveries, upkeep, job releases, new decisions, termination |
| An answer completing exactly at its deadline | Too late, since expirations come first |
| Identical completion times | Seeded random order |
| Job mix | Exact in every batch, in a seeded random order. Rounded by largest remainder if shares do not divide evenly |
| Reservations per agent | One |
| Inference charge timing | Before the action, including invalid actions |
| Wait | 1 to 60 s, starting when the action completes. Rounded up to whole turns in equal-turn mode |
| Messages | Private or broadcast, free and instant. Over-length messages are rejected. Delivery latency is configurable |
| Token counting for messages | One tokenizer for all models: up to eight word characters, or one symbol, per token |
| Inactive agents | Make no decisions. Messages wait for them |
| Agent IDs | Neutral, and shuffled between groups by the seed |
| Credit precision | Integer thousandths |

## Calibration findings

From scripted pilot runs (five seeds each). The baseline was not changed.

- **Speed decides everything in the latency-based baseline.** In `examples/speed_only.json`, ten agents at 1 s compete with ten at 4 s, with the same strategy and accuracy. All slow agents went bankrupt in every run. In `examples/speed_by_accuracy.json`, slow agents at 90% accuracy also all went bankrupt, while fast agents at 60% all survived. Fast agents take almost every job first, so any quality advantage of a slower model may be invisible at these settings.
- **Accuracy barely affects the total in equal-turn mode when all agents are greedy.** Final credits range from 2,884 at 50% accuracy to 2,990 at 100%, because 68% to 86% of reservation attempts collide on the same few high-paying jobs.

`docs/PILOT_RESULTS.md` has the full table.
