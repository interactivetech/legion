# Nine-hour maze scaling follow-up — 2026-12-02

Cooperative four-agent teams won on **4/5 fully matched mazes**, compared with
**1/5 for solo**. This is a descriptive result: one primary measurement was invalid,
so the preregistered primary matrix is incomplete and its confirmatory test is withheld.

## Study status and protocol

All 30 primary conditions were attempted, with **29 valid measurements** and one
excluded attempt. No attempts were interrupted. The study used **7h 12m 41s** of
its 9-hour cumulative active budget, leaving **1h 47m 19s**. The eight-agent
engineering check required at least two hours remaining, so neither it nor the
four eight-agent extension measurements ran. The saved engineering state is
`pending`; it did not fail a capacity check. No eight-agent result is implied.

The [frozen study](../../studies/scaling-9h.yaml) selected six new task identifiers
with seed 93417 and rotated the five primary conditions between tasks. Conditions
ran sequentially against the existing endpoint. Each agent used the pinned dataset
revision `0dfa43b3a7e996f3abdf6fa9286d900dfd128998`, model `qwen3.8-27b`, low
reasoning, a 262144-token context, 32768-token response ceiling, 1200-second request
timeout, a 30-minute search window and 210 moves. Larger teams therefore received
larger total move and inference budgets. Historical pilot and qualifying smoke
results are excluded from these measurements.

## Success rates across available valid measurements

These rows use all valid measurements for each condition; the solo denominator
is five, while each team denominator is six. Use the matched table below for
comparisons with a common task denominator. Intervals are Wilson 95% intervals.

| Condition | Verified wins / valid runs | Success | 95% interval |
|---|---:|---:|---:|
| Solo | 1/5 | 20.0% | 3.6–62.4% |
| Independent 2 | 2/6 | 33.3% | 9.7–70.0% |
| Independent 4 | 2/6 | 33.3% | 9.7–70.0% |
| Cooperative 2 | 3/6 | 50.0% | 18.8–81.2% |
| Cooperative 4 | 4/6 | 66.7% | 30.0–90.3% |

## Five matched mazes

This cohort contains `maze-t04`, `maze-t05`, `maze-t31`, `maze-t06` and `maze-t21`.
Every point in the figure uses these same five mazes. `maze-t03` is excluded from
this cohort because its solo attempt was invalid.

| Condition | Verified wins / matched mazes | Success |
|---|---:|---:|
| Solo | 1/5 | 20% |
| Independent 2 | 1/5 | 20% |
| Independent 4 | 1/5 | 20% |
| Cooperative 2 | 3/5 | 60% |
| Cooperative 4 | 4/5 | 80% |

![Verified success on five matched mazes, with Wilson 95% intervals](success.png)

The preregistered cooperative-four versus solo comparison has four cooperative-only
wins, one solo-only win, zero joint wins and zero joint losses across these five
paired mazes: a descriptive difference of **+60 percentage points**. There are no
joint successes for this comparison, so no paired exit-latency estimate is available.
The exact paired McNemar p-value remains absent because the full 30-measurement
primary matrix is incomplete.

## Outcomes by maze

`W` denotes verified in-window success; `L` denotes a valid search loss;
`D` denotes a valid deadline loss; `X` denotes an excluded attempt.

| Maze | Solo | Independent 2 | Independent 4 | Cooperative 2 | Cooperative 4 |
|---|:---:|:---:|:---:|:---:|:---:|
| maze-t04 | W | W | L | W | L |
| maze-t05 | L | L | L | D | W |
| maze-t31 | L | L | W | L | W |
| maze-t06 | L | L | L | W | W |
| maze-t03 | X | W | W | L | L |
| maze-t21 | L | L | L | W | W |

The excluded attempt was solo on `maze-t03`: native evidence recorded maze moves
before the search-start timestamp (`early_moves: true`). It is retained as an
`infrastructure_failure` receipt and is not counted as a search loss. Its native
Trial completed and its model events showed no observed provider errors. Thus,
`no_errors_observed` in the event reliability field does not establish protocol
validity. All 30 attempts had that event reliability classification, while only
29 met the measurement-validity requirements. No replacement attempt was added.

## Cooperation comparisons at equal team size

Both comparisons below have six matched mazes and are descriptive.

| Team size | Cooperative-only wins | Independent-only wins | Joint wins | Joint losses | Success difference |
|---|---:|---:|---:|---:|---:|
| 2 | 2 | 1 | 1 | 2 | +16.7 percentage points |
| 4 | 3 | 1 | 1 | 1 | +33.3 percentage points |

Each comparison has only one jointly successful maze. On those joint successes,
independent/cooperative exit times were **170.3s / 421.8s** at size two and
**330.9s / 618.5s** at size four. Cooperation won on more mazes here but was slower
on these individual joint successes; these single-pair timings do not establish
a general latency effect.

## Recorded work and inference

Totals below cover all six attempts per condition, including the excluded solo
attempt. They are recorded event/verifier totals, not measurements over just the
five-maze matched cohort. Input and output columns remain separate; no dollar
cost, GPU execution concurrency or resource-efficiency claim is inferred.

| Condition | Moves | Input tokens | Output tokens | Board posts |
|---|---:|---:|---:|---:|
| Solo | 1,210 | 515,866 | 71,595 | 0 |
| Independent 2 | 2,400 | 643,965 | 89,784 | 0 |
| Independent 4 | 4,398 | 3,406,088 | 248,254 | 0 |
| Cooperative 2 | 1,535 | 1,514,115 | 185,147 | 97 |
| Cooperative 4 | 2,798 | 1,854,695 | 217,717 | 50 |

Recorded cache-read tokens were zero for all conditions. Token accounting covers
the recorded assistant messages, including initialization, rather than an isolated
search-only estimate. Missing conditions are not losses. The small cohort, wide
intervals and increased budgets per team limit interpretation; these results do
not establish statistical significance or efficient scaling.

## Saved results and provenance

- [Summary JSON](summary.json): frozen protocol, counts, intervals, paired outcomes,
  metric totals and reliability.
- [Per-attempt CSV](scores.csv): selected measurement fields for all 30 attempts;
  local paths and lifecycle payloads are omitted from this portable copy.
- [PNG figure](success.png) and [SVG figure](success.svg): five-maze matched cohort.
  The SVG has trailing whitespace normalized for repository checks.

This report snapshots the local result root `runs/s3-maze-9h-v1` on 2026-12-02.
Raw controller/worker logs, board exports, credentials, downloaded datasets and
agent workspaces are not included in this report directory. The source summary
SHA-256 is:

`0694e3a808c6cc19a359ad6f8651df14a549905f44f2a2173c60a4f035b51da8`

To regenerate the scorer artifacts from the original local evidence:

```sh
uv run --with matplotlib python experiments/s3-maze/score.py runs/s3-maze-9h-v1
```

## Collaboration follow-up

[Message-board collaboration audit](collaboration/README.md) traces per-post exposure, observed information use,
contributor concentration, duplicate exploration and communication cost, with
explicit limits on adoption and causal attribution.
