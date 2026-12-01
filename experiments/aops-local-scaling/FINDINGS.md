# SmallMath agent-scaling pilot: findings and next experiments

**Report date:** 2026-12-01  
**Primary results:** `runs/smallmath-6min/` (local artifacts, not committed)  
**Verdict:** No accuracy scaling benefit was demonstrated. Collaboration produced useful
cross-checks, but the solo operator already answered every selected problem correctly.
Larger teams also had substantially more turn timeouts.

## 1. Question and experiment

We asked whether adding workers improves the final answer selected by a fixed operator.
The experiment tested **one operator with 0, 1, or 3 workers**, giving total team sizes
of **1, 2, and 4 agents**. The operator's exact-answer grade was the primary score;
the best worker answer was not substituted for the operator's answer.

| Component | Configuration |
| --- | --- |
| Operator | `RadixArk/Qwen3.8-Flash-Next-NVFP4`, endpoint on port 8000 |
| Workers | `qwen3.8-27b`, endpoint on port 8001; server reported `RedHatAI/Qwen3.8-27B-INT4` |
| Execution | Local Legion controller and workers, Pi harness, Docker Trials |
| Communication | One local message board per run, shared across both roles |
| Dataset | `HuggingFaceSwarms/SmallMath` |
| Dataset revision | `57dbf3f7e83aa8c5c980387a2216d7bb87e4e7cc` |
| Measured problems | Six: first two in each pinned level-3, level-4, and level-5 index |
| Plumbing smoke | Separate level-1 problem, `smallmath-0064`; excluded from measured scores |
| Final timing protocol | Protocol 4: 360-second turn limit and solving window for both roles |
| Run watchdog | 900 seconds, including startup and final synthesis allowance |
| Other limits | Eight model calls per turn; 4,096-output-token loop threshold |
| Retry policy | At most one infrastructure retry per condition; no retry of completed wrong answers |

The token threshold is checked between turns and may overshoot; it is not a hard generation
cap. The final operator review is an additional turn. Larger teams receive more total
compute, so this is not an equal-compute experiment. Sampling used server defaults rather
than a newly controlled sampling protocol.

The initial AoPS task source was inaccessible. SmallMath supplied an accessible Harbor
task format with the same answer-file contract and reused exact-number grading. The
original `aops-local-scaling` folder name was retained for command compatibility.

## 2. Final results

The driver stopped after attempting all **18 planned conditions**. There were **22 measured
attempts**: 14 completed attempts and eight timeout attempts. Four conditions failed on
both their first attempt and their permitted retry. No experiment processes or containers
were running when the final status was checked.

| Total agents | Workers | Valid conditions | Operator accuracy on valid conditions |
| --- | --- | --- | --- |
| 1 | 0 | 6/6 | 6/6, 100% |
| 2 | 1 | 6/6 | 6/6, 100% |
| 4 | 3 | 2/6 | 2/2, 100% |

These accuracy percentages have different denominators. The valid completion rate for
four-agent teams was **33%**, compared with 100% for the smaller teams, in this small pilot.
Timeouts are infrastructure outcomes, not zero-score mathematical answers.

### Per-problem comparison

| Problem | Level | 1 agent | 2 agents | 4 agents |
| --- | --- | --- | --- | --- |
| `smallmath-0121` | 3 | Correct, valid | Correct, valid | Correct, valid |
| `smallmath-0154` | 3 | Correct, valid | Correct, valid | Correct, valid |
| `smallmath-0032` | 4 | Correct, valid | Correct, valid | Timeout on both attempts |
| `smallmath-0036` | 4 | Correct, valid | Correct, valid | Timeout on both attempts |
| `smallmath-0037` | 5 | Correct, valid | Correct, valid | Timeout on both attempts |
| `smallmath-0039` | 5 | Correct, valid | Correct, valid | Timeout on both attempts |

**Important nuance:** the native verifier recorded operator reward 1.0 in every saved
measured attempt, including all eight timeout attempts. Those attempts remain excluded
under the predefined rule that interrupted turns invalidate a run. This shows that an
answer can be correct while the full team fails the completion protocol. It does not
justify silently relabeling those runs as valid after observing their grades.

The two smoke conditions also completed successfully: both agents in the one-worker smoke,
and all four agents in the three-worker smoke, received reward 1.0. Their durations were
approximately 8 minutes 18 seconds and 8 minutes 28 seconds. These are plumbing checks,
not additional benchmark questions.

### What the figure measures

The current accuracy figure uses the intersection of problems completed at every team
size: **only `smallmath-0121` and `smallmath-0154`**. Its result is a flat 100% curve.
Both are level-3 problems; the figure says nothing about valid four-agent performance
on the level-4 or level-5 problems.

Bootstrap intervals on two universally successful problems can collapse to a point.
That is not evidence of precise population accuracy. Completion counts and per-problem
outcomes must accompany the curve.

The scorer scans every receipt, including smoke receipts. Its CSV and some completion
counts therefore include smoke runs; the matched curve does not, because there is no
operator-only smoke condition. Counts in this report explicitly exclude the smoke task.

## 3. Where additional agents helped—and where they did not

### Observed contributions

- **Independent verification worked.** On `smallmath-0121`, operator and worker independently
  counted square residues modulo three, obtained the same probability, and cross-checked
  it computationally. Their four board posts documented the reasoning and agreement.
- **The coordination infrastructure worked.** Agents shared reports across role workers,
  wrote separate answer artifacts, and were graded by the existing task verifier.
- **The operator sometimes remained correct without successful worker submissions.** On
  `smallmath-0037`, the valid one-worker run had operator reward 1.0 and worker reward 0.0.
  The final-answer metric therefore correctly differs from “every worker was correct.”

These observations establish functioning collaboration and verification. They do **not**
establish that communication caused a better answer: the solo operator was already correct.

### Benefits not demonstrated

- **Accuracy:** adding workers did not improve any measured operator grade over the solo
  condition. The six-problem sample had a complete baseline ceiling.
- **Efficiency:** the study did not control total compute, and observed verification could
  be expensive. For `smallmath-0121`, deduplicated assistant-message usage recorded about
  **1,377 output tokens solo versus 5,242 with one worker**, roughly **3.8 times as many**,
  for the same correct answer. This is one illustrative case, not an aggregate cost estimate.
- **Wall-clock speed:** no consistent speedup was established. Among valid runs with a
  recorded driver duration, mean elapsed times were approximately **6.0 minutes** for solo
  (six records), **7.2 minutes** for one worker (five records), and **8.4 minutes** for three
  workers (two records). These are different subsets and include startup, fixed loop waits,
  synthesis, and shutdown. One recovered run lacks a driver duration. They are not a clean
  measurement of time to first correct answer.
- **Reliability:** three-worker teams timed out on all four harder problems, twice each.
  More agents increased failure exposure in this configuration.

There was an isolated faster one-worker run on `smallmath-0037`, but one unreplicated
wall-clock observation cannot establish a speed benefit or attribute it to collaboration.

## 4. Interpretation and limitations

1. **Model-specific difficulty matters more than the dataset label.** Levels 3–5 did not
   provide accuracy headroom for this operator. Difficulty must be calibrated against
   the actual evaluated model, harness, grading, and budget.
2. **This was a heterogeneous team.** The worker model was not the operator model. We did
   not test whether several Qwen 27B agents outperform one Qwen 27B agent.
3. **Concurrency and extra computation were confounded.** Three workers shared one endpoint.
   Server contention is a plausible explanation for timeouts, but was not established by
   latency, queueing, or GPU telemetry. Long reasoning, repeated checking, and orchestration
   behavior are other explanations to investigate.
4. **The strict validity rule is informative but restrictive.** A worker timing out after
   the operator has submitted a correct answer invalidates the condition. Report both task
   submission and full-run health in future work, with rules fixed before measurement.
5. **Six problems and one completed attempt per valid condition are insufficient for a
   broad scaling claim.** Infrastructure retries are not independent experimental repetitions.
6. **Matched filtering favors the surviving subset.** Here it removes every harder problem
   from the three-size curve. The conditional accuracy curve alone hides that failure mode.
7. **The experiment did not isolate communication.** There was no matched condition with
   independent worker candidates and the same final aggregator but no inter-agent discussion.

Earlier development runs used different time limits and should not be pooled with the final
protocol-4 results. Development exposed operator-endpoint 503 failures, controller timeouts
that still left normal zero-reward Trial results, and a shutdown race in the driver. The
shutdown race affected one final measured receipt; its completed native bundle was recovered
without rerunning the task. Receipts retain the recovery annotation.

## 5. Follow-up questions

- When does each agent first produce a complete answer, and how much of its remaining
  turn is additional checking, waiting, or discussion?
- Do worker timeouts happen before or after useful reports and submissions?
- How do endpoint queue time, time to first token, generation rate, and error rate change
  at worker concurrency 1, 2, and 3?
- Do workers find alternative answers, or mostly reproduce the operator's first approach?
- Does the operator ever correct an initially wrong answer because of a worker report?
  Does a worker ever cause the opposite change?
- Would several homogeneous Qwen agents help on questions with a genuinely intermediate
  Qwen baseline solve rate?
- Does communication outperform independent sampling plus the same answer selector?
- Can improvements survive an equal-total-token comparison, rather than only receiving
  more compute per team?
- Should a future study separately score submission by deadline, successful finalization,
  and full-agent completion, rather than collapsing them into one outcome?

## 6. Recommended next experiments

### First: diagnose scaling overhead and stopping behavior

Use a tiny fixed task to profile worker concurrency 1, 2, and 3. Separately measure setup,
endpoint queueing, inference, tools, board activity, first submission, final submission,
and shutdown. Compare simultaneous candidates with sequential independent candidates at
the same candidate count. Instrument server errors and retries. This separates serving
capacity from reasoning and teamwork before another expensive sweep.

Keep mathematical errors, malformed submissions, turn timeouts, endpoint outages, and
driver failures as distinct categories. A successful health probe is not a full task-turn
capacity test. If trying earlier termination after submission, predeclare it as a new
protocol and rerun all comparison conditions rather than regrading selectively.

### Next substantive math experiment: audited screened DeepMath

The candidate is the user's [screened DeepMath dataset](https://huggingface.co/datasets/mendeza-umd/deepmath-103k-qwen-3-8-27b-screened-v1-provisional-21),
inspected at revision `5ad55d34498601997f551d5080301648e26e9db6`.

- Audit reference answers and extraction failures before treating its success buckets
  as mathematical difficulty. All 21 items are provisional; 13 have screening parse
  failures. The six Boolean items all have “yes” references, so use a better-balanced
  or non-Boolean subset for the first accuracy experiment.
- Recalibrate solo accuracy under the actual deployment. Historical screening allowed
  131,072 output tokens with thinking enabled, unlike this Legion pilot.
- Start with homogeneous Qwen 27B teams, matching the screened model more directly.
  If retaining the stronger operator, measure its solo baseline before selecting the set.
- Freeze audited, intermediate-success tasks before the main experiment; do not select
  only questions on which collaboration later happens to win.
- Compare solo solving, independent candidates plus aggregation, and communicating
  candidates plus aggregation at total team sizes 1, 2, and 4. Match the aggregator and
  its allowance between team conditions. Use fresh sampling repetitions.
- Score the selected final answer. Report “any candidate correct” separately as an oracle
  diagnostic, not as deployed team accuracy. Add tokens and runtime alongside accuracy.

The dataset is parquet rather than a Harbor task repository, so it needs audited plain
Harbor packaging and grading. The existing 21 items may not yield enough clean,
intermediate-difficulty questions; extending the screened pool may be necessary.

### Fast existing-task demonstration: s3-maze

Use the repo's [s3-maze experiment](../s3-maze/spec.yaml), adapted to local Docker and the
existing model endpoints. Its move budget creates an explicit opportunity to divide a
search. Compare 1, 2, and 4 agents on the same trees, both with independent search and with
communication. Measure team success, unique exploration, repeated exploration, total moves,
tokens, and time. A team win is the task's natural metric, but it must be compared with
independent best-of-N to identify a cooperation benefit.

The dataset's ideal-search analysis motivates the experiment; it is not an observed LLM
result or a promised outcome. Preserve the per-agent move budget and report the resulting
increase in total team resources.

### Later: pybot with an external quality evaluation

The repo's [pybot task](../pybot/README.md) is a richer shared-code collaboration setting,
but its pinned per-agent verifier always writes zero. A useful study needs a frozen,
held-out bot-quality evaluation, identical initial repositories, independent world resets,
and repeated runs. PR and merge counts are activity metrics, not quality scores. Its world,
sandbox, repository, and review/merge infrastructure make it a larger follow-up than the
next short scaling pilot.

## 7. Evidence and reproducibility

- Primary evidence: each measured attempt's `attempt.json`, native bundle, public
  `events.jsonl`, answer artifacts, verifier rewards, and `board/export/board.jsonl`
  under `runs/smallmath-6min/`.
- Analysis reads native outcomes with `legion.results.load`; timeout exclusions also
  inspect controller `turn_interrupted` events. Worker rewards are diagnostics.
- [Experiment configuration and commands](README.md), [driver](run.py),
  [qualification rules](evidence.py), and [scorer](score.py) are committed in this folder.
- Local artifacts and credentials are not part of this report or the Git commit. Run
  directories can contain board and controller tokens; do not publish them wholesale.
- To regenerate the existing figures and tables manually, from the repository root:

```sh
uv run --with matplotlib python experiments/aops-local-scaling/score.py runs/smallmath-6min
```

This writes `accuracy.png`, `accuracy.svg`, `scores.csv`, and `summary.json` in the result
root. The assistant did not launch any jobs to prepare this report.
