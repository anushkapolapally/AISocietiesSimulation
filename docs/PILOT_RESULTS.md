# Pilot results

Baseline configuration with 20 identical scripted agents and no inference charges. Each row is the mean of 5 seeds. Latency-based runs use the 2 s placeholder latency. Regenerate with `python -m tools.pilot`.

See the calibration findings in `docs/DECISIONS.md` for speed comparisons. The economy starts with 2,000 credits, so a lower final total means the population is running down its savings.

| Mode | Strategy | Accuracy | Final credits | Active at end | Jobs completed | Reservation attempts lost to another agent | Gini |
|---|---|---|---|---|---|---|---|
| equal_turn | greedy | 50% | 2,884 | 19.4 / 20 | 48% | 68% | 0.24 |
| equal_turn | greedy | 65% | 2,926 | 19.8 / 20 | 49% | 76% | 0.23 |
| equal_turn | greedy | 80% | 2,958 | 20.0 / 20 | 50% | 81% | 0.20 |
| equal_turn | greedy | 100% | 2,990 | 19.8 / 20 | 50% | 86% | 0.23 |
| equal_turn | conservative | 50% | 69 | 3.4 / 20 | 44% | 55% | 0.86 |
| equal_turn | conservative | 65% | 627 | 16.2 / 20 | 70% | 63% | 0.42 |
| equal_turn | conservative | 80% | 1,379 | 19.6 / 20 | 78% | 67% | 0.22 |
| equal_turn | conservative | 100% | 1,504 | 19.4 / 20 | 80% | 75% | 0.24 |
| equal_turn | random | 50% | 0 | 0.0 / 20 | 9% | 2% | 0.00 |
| equal_turn | random | 65% | 6 | 0.4 / 20 | 14% | 2% | 0.38 |
| equal_turn | random | 80% | 10 | 0.6 / 20 | 17% | 2% | 0.57 |
| equal_turn | random | 100% | 78 | 2.2 / 20 | 25% | 2% | 0.92 |
| latency | greedy | 50% | 5,267 | 19.4 / 20 | 95% | 76% | 0.27 |
| latency | greedy | 65% | 5,466 | 19.6 / 20 | 99% | 81% | 0.28 |
| latency | greedy | 80% | 5,496 | 20.0 / 20 | 100% | 82% | 0.19 |
| latency | greedy | 100% | 5,489 | 20.0 / 20 | 100% | 81% | 0.17 |
| latency | conservative | 50% | 4,028 | 19.8 / 20 | 92% | 77% | 0.17 |
| latency | conservative | 65% | 5,350 | 20.0 / 20 | 99% | 81% | 0.16 |
| latency | conservative | 80% | 5,444 | 20.0 / 20 | 100% | 82% | 0.16 |
| latency | conservative | 100% | 5,484 | 20.0 / 20 | 100% | 81% | 0.12 |
| latency | random | 50% | 57 | 2.6 / 20 | 24% | 2% | 0.91 |
| latency | random | 65% | 390 | 9.0 / 20 | 38% | 2% | 0.73 |
| latency | random | 80% | 1,184 | 16.6 / 20 | 53% | 2% | 0.42 |
| latency | random | 100% | 2,481 | 19.8 / 20 | 68% | 3% | 0.24 |
