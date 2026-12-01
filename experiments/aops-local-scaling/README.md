# Local SmallMath scaling pilot

See [the completed pilot's findings](FINDINGS.md) for results, scaling limitations,
and recommended follow-up experiments.

Current timing is protocol 4, configured with `--turn-timeout`; numbered
protocol sections below retain the history of earlier smoke fixes.

Use the public SmallMath Harbor tasks at revision
`57dbf3f7e83aa8c5c980387a2216d7bb87e4e7cc`. One fixed operator on port 8000
works with 0, 1, or 3 workers on port 8001. Only the operator's exact-answer
Harbor reward counts. Six fixed problems (the first two tasks at each of levels 3, 4, and 5
in the pinned subset indexes) give 18 cells. No task or grader modifications, HF Jobs,
Spaces, sandboxes, or buckets are involved.

## Prepare

Python 3.12+, uv, Docker with Compose, access to both model endpoints from
host and containers, and public downloads from `HuggingFaceSwarms/SmallMath`
are required. No HF token or login is needed. Set credentials in your shell; never commit them:

```sh
uv sync --all-extras
export OPERATOR_API_KEY='<port 8000 key>'
export WORKER_API_KEY='<port 8001 key>'
export OPERATOR_CONTEXT_WINDOW='<verified positive integer from server configuration>'
```

The operator model is `RadixArk/Qwen3.8-Flash-Next-NVFP4`; the worker is
`qwen3.8-27b`, reporting 262144 context tokens. Port 8000 does not report its
context window via `/v1/models`: obtain the actual served limit, rather than
guessing. Sampling uses the servers' existing defaults; keep server settings
unchanged and record them with your run notes. The driver checks public dataset access before starting services. An optional
HF token can increase download rate limits, but is not required.

## Run

From the repository root:

```sh
uv run python experiments/aops-local-scaling/run.py --plan
uv run python experiments/aops-local-scaling/run.py --smoke
uv run python experiments/aops-local-scaling/run.py --smoke --smoke-workers 3
uv run python experiments/aops-local-scaling/run.py
uv run --with matplotlib python experiments/aops-local-scaling/score.py runs/smallmath-local-scaling
```

Add `--watch` to launch, display each attempt's board URL and operator token,
and stream events from all agents in the same terminal. It automatically follows
the next cell and retries, so you do not need to find controller files or swarm
names yourself:

```sh
uv run python experiments/aops-local-scaling/run.py --watch --root runs/smallmath-v4-validation
```

The flag also works with `--smoke` and `--smoke-workers`. The two successful
smokes must be in the same result root before starting the matrix. Tokens printed
with `--watch` grant control of that attempt's board; keep terminal recordings
private. The board runs on Linux localhost; a remote browser still needs an SSH
port forward. Event watcher diagnostics go to each attempt's `watch.log`; a
watcher failure does not cancel the experiment. Its process is stopped when the
attempt finishes, and the attempt outcome is printed before moving on.

The smoke problem is outside the measured subset. Inspect its driver log,
board export, operator answer and verifier result before launching the matrix.
The second smoke uses three workers; confirm startup, latency and container
memory before trusting the two-hour schedule. Both smoke sizes must complete
before the driver admits measured runs.
Strict launch preflight checks both configured models' structured tool calling.
A worker replica count of zero still leaves its endpoint configured and checked.

Each cell starts a fresh board, then launches through `legion launch` in its
own private working directory. Both role workers use the same localhost board
through socket proxies; containers do not need to reach host localhost.
The operator is always `agent-001`. Workers claim different approaches and
report evidence. The baseline operator receives the same instructions and time.
The driver strips inherited `LEGION_*` settings to avoid targeting another run.

The current driver defaults to a 360-second solving window from each role's
first turn, then the operator receives a final review prompt. Turns have a
360-second timeout; `--turn-timeout` configures both values. Each agent has
a 4096-output-token loop threshold; this is checked between turns and can
overshoot, and the final prompt has its own allowance. Reports can wake agents;
workers are capped at two wakes and the operator at three. More workers receive
more total compute. This is not an equal-compute comparison or a hard token cap.

The first pass has a 90-minute admission budget; remaining time permits one
retry of each infrastructure failure. Completed wrong answers are never retried.
Conditions rotate across problems. `--minutes` defaults to 120; no new attempt
starts with less than a full watchdog window left. At the default six-minute turn limit,
the driver allows up to fifteen minutes per cell:
launch or cleanup can overrun, and cleanup is allowed to finish safely after
the admission deadline. If the smoke cannot meet the schedule, revise and
freeze the protocol before any measured runs. The CLI `--plan` is offline.

## Results and recovery

Each attempt saves an atomic `attempt.json`, `driver.log`, latest controller
`status.json` (usage/health diagnostics), board exports, and the native local
bundle. Credentials remain in protected board/current files, not receipts.
Directories are mode 0700. Keep the entire result root private.
The scorer uses `legion.results.load`, writes attempt-level `scores.csv` and
`summary.json`, and plots `accuracy.png` / `accuracy.svg` only when at least
one problem completed at all three sizes. Intervals resample the common set
of problems with a fixed bootstrap seed; six problems give coarse, uncertain
estimates. No curve is manufactured for missing data. Worker rewards are
available in native bundles, but never included in the team score.

Rerun the same command/root to resume: completed cells are skipped, and cells
with one settled infrastructure failure get one more attempt. A receipt still
marked `running` requires manual inspection. Unexpected driver failures abort
admission rather than silently continuing with potentially live containers.
Inspect `.legion/current` in that attempt directory, then stop only its run:

```sh
LEGION_CURRENT=/absolute/attempt/.legion/current uv run legion stop <swarm> --delete --yes
```

Preserve logs and verify shutdown before marking an interrupted receipt as
`driver_error`. Do not delete unrelated containers or controllers. A flat or
negative trend is a valid pilot result. This configuration does not claim to
reproduce the unavailable reference screenshot exactly.

## Dataset and compatibility

The experiment folder and script paths retain their original `aops-local-scaling`
name so existing commands still work. The task source, run names and default
result root now use SmallMath; old AoPS results and smoke receipts are not reused.
Use a fresh root for this dataset. No Legion API or task grader changed.

Measured tasks are `smallmath-0121`, `smallmath-0154` (level 3),
`smallmath-0032`, `smallmath-0036` (level 4), and `smallmath-0037`,
`smallmath-0039` (level 5). Smoke uses `smallmath-0064` (level 1).
Selection uses pinned index order, not observed model performance.

SmallMath reuses the AoPS exact-number verifier and the same answer-file contract.
Its source is MathArena/smallmath and its license is CC BY-NC-SA 4.0; retain the
upstream attribution and license when redistributing task materials. See
<https://huggingface.co/datasets/HuggingFaceSwarms/SmallMath>.

## Turn timeouts

A Harbor verifier may return zero and close normally even when the controller
interrupted every model turn. The driver and scorer therefore also inspect
`turn_interrupted` events in the public event export. Such runs are infrastructure
outcomes, excluded from scores and smoke qualification, including older receipts
that said `completed`. A failed smoke is eligible for one retry; its original
logs are retained. Do not launch the matrix until the smoke completes without
interruptions. The current 180-second turn timeout must be validated against your
model latency; host-side model preflight alone does not validate a full task turn.

## Timing protocol 2 (after the first failed smoke)

Cold setup took about 90 seconds. The previous 240-second watchdog stopped the
run just as its 150-second solving phase ended, before final synthesis could
finish. Turns now allow 180 seconds, and the driver watchdog allows 600 seconds
including startup. Watchdog stops are explicitly classified as timeouts, even
if the final verifier returns zero normally. Automatic resume prompts after a
stuck turn are disabled; a timeout remains a failed attempt rather than creating
unplanned extra work.

Rerun the existing `--smoke` command: it retains r0 and makes r1. Alternatively,
use a fresh `--root runs/smallmath-v2` for both smokes and the measured run.
Receipts record their timing protocol; measured runs reject roots containing older protocol
cells. Do not run old and new driver versions simultaneously.

The two-hour limit still controls admission, but this wider safety allowance
means the 18-cell matrix is not guaranteed to finish in two hours. Inspect both
smoke durations before committing to that matrix; report missing cells honestly.
A successful quick connectivity probe is not evidence that a full model/tool
turn meets its deadline. If the longer smoke still times out, inspect Pi and
restricted-container network logs before further increasing timeouts.

## Protocol 3: bounded turns and a simple smoke

The plumbing smoke now uses level-1 `smallmath-0064`, disjoint from the six
measured tasks. The previous level-3 smoke mixed infrastructure validation with
extended mathematical checking: the operator submitted and communicated, but
the worker kept verifying until its turn timed out. The new role instructions
require an early submission/report and at most one short computational check.
Each turn allows eight model calls instead of thirty. The experiment exposes
board post/read only, so agents cannot call `wait` with invented arguments or
spend their turn waiting. No global Legion tool or API has been removed.

Use `--root runs/smallmath-v4` for both smokes and the later matrix; older receipts
cannot qualify protocol 3. The easy smoke checks plumbing, not whether harder
measured problems fit the runtime budget. Do not interpret a worker-generated
Python exception as a bug in Legion: retain it as part of that agent's trace.

A smoke qualifies only when all agents leave nonempty answer artifacts and post
to the board, in addition to finishing without interrupted turns. A wrong answer
can qualify this plumbing check; missing submissions or no communication cannot.

## Protocol 4: rerun with a longer turn allowance

The driver now accepts `--turn-timeout SECONDS` (default 360). It applies the
same per-turn allowance and solving window to both roles, including the operator-only
baseline. The driver watchdog becomes `2 * SECONDS + 180`, allowing cold setup,
the solving phase, and a final operator turn. At 360 seconds this is 900 seconds.
The existing output-token threshold and eight-model-call cap remain unchanged.
Standalone spec defaults retain protocol-3 timing so an already-running older
driver does not silently change timing when it copies another cell's spec.
The new driver always supplies its explicit timing environment variables.

Start a fresh result root, and repeat both smokes with matching timeouts. Previous
protocol receipts or a different turn limit cannot qualify or resume this run.
Receipts record the turn limit, solving window, and watchdog. For example:

```sh
uv run python experiments/aops-local-scaling/run.py --smoke --turn-timeout 360 --watch --root runs/smallmath-6min
uv run python experiments/aops-local-scaling/run.py --smoke --smoke-workers 3 --turn-timeout 360 --watch --root runs/smallmath-6min
uv run python experiments/aops-local-scaling/run.py --turn-timeout 360 --minutes 180 --watch --root runs/smallmath-6min
```

`--minutes` defaults to 120. A 180-minute budget is an optional extension for
this slower rerun; retain `--minutes 120` to keep the original two-hour budget,
with a greater chance of missing cells. The first pass uses 75% of the requested
admission budget; the remainder is for infrastructure retries. Every new attempt
needs enough remaining time for the full watchdog. Cleanup may extend past the
admission deadline. A longer timeout reduces timeout-related missing results;
it neither guarantees all cells finish nor guarantees that larger teams score higher.

Allow the old driver to finish before starting the new experiment if both use
the same model servers; do not mix old and new timing protocols in one figure.
No jobs are launched by the assistant; these are commands for the operator.

## Normal completion racing shutdown

The driver skips explicit stop after finding a final bundle. When a forced stop
is needed, it pins the exact live controller URL/token rather than letting a
stale `current` file fall back to localhost:7860. If completion races that stop,
it accepts the saved bundle only after the controller has exited.

On resume, an older `CalledProcessError` receipt can be recovered when its one
native bundle is completed, contains no interrupted turns, and its controller
is gone. Recovery preserves the previous failure in `recovered_from`; all other
infrastructure failures keep the existing retry policy. Resume with the same
root and timeout to retain successful work.
