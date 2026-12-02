# s3-maze: local scaling and cooperation pilot

The original `spec.yaml` is the Slurm recipe. `local.yaml` and `run_local.py`
add a local Docker pilot without modifying the maze tasks.
All agents use `qwen3.8-27b` at `http://100.36.106.121:8001/v1` with
`WORKER_API_KEY`. There is no model operator. The human launches every command.

## Protocol

Two frozen protocols are supported: the original six-minute search and the
30-minute `--diagnostic` search validated by the recent smokes. Every condition
in one result root uses the same protocol; results from the two are never pooled.

Pin: `HuggingFaceSwarms/s3-maze` at
`0dfa43b3a7e996f3abdf6fa9286d900dfd128998`.
Measured trees: `maze-t01`, `maze-t09`, `maze-t17`. Smoke: `maze-t32` only.

Each measured tree has five conditions: solo; independent teams of two and four;
and communicating teams of two and four. That is 15 conditions. One worker
hosts the whole team. Independent runs have no board resource, tools, or token.
Cooperative runs use one shared local board through mounted socket proxies.
Both modes allow agent-written scripts, local random tie-breaking, visited-room
tracking, and batching of observed moves. No hidden tree, oracle path, grader
files, or prewritten search algorithm is given to measured agents.

The dataset enforces 210 accepted moves per agent. Each run initializes all
Trials using a no-movement prompt. Only after every agent is idle with that turn
completed does the driver dispatch search prompts and start the six-minute clock.
Any observed move before the barrier invalidates the attempt. There are 150
model calls per turn, no SmallMath output-token loop threshold, and a 420-second
search-turn safety timeout, longer than the search deadline. The keepalive loop
never sends another automatic prompt during the experiment. Arrival is checked
in the maze service; the first exit ends the search.

The three-hour admission budget reserves 30 minutes for one infrastructure retry
per condition. Conditions rotate between trees. Ten minutes is the admission
allowance per attempt, not a guaranteed runtime: setup, draining and separate
verifier containers can take longer. Cleanup is allowed to finish beyond the
admission deadline. Check smoke durations before committing to the matrix. A
partial matrix is preserved and can be resumed manually with the same root.

## Manual setup and launch

Python 3.12+, uv, Docker Compose, and connectivity to the endpoint from task
containers are required. Dependencies are the existing Legion dependencies.
An optional HF read token may be needed for task access in your account.

```sh
uv sync --all-extras
export WORKER_API_KEY='<port 8001 key>'
uv run python experiments/s3-maze/run_local.py --plan --root runs/s3-maze-local
uv run python experiments/s3-maze/run_local.py --prepare --root runs/s3-maze-local
```

`--plan` is offline and starts nothing. `--prepare` is a user-launched operation:
it downloads the pinned snapshot, copies it to regular files under the result
root's `dataset/`, runs the dataset's no-container checks, builds
all four task compose images and their verifier images, and records preparation
only after success. Cold preparation is outside the measured session budget.
The task grader's oracle and negative checks belong to this preparation step;
no oracle evidence or path is copied into measured agent containers.

Run these sequentially; smoke losses can qualify, but infrastructure failures
cannot. The cooperative smoke needs posts from at least two distinct senders.

```sh
uv run python experiments/s3-maze/run_local.py --smoke --agents 1 --watch --root runs/s3-maze-local
uv run python experiments/s3-maze/run_local.py --smoke --agents 4 --watch --root runs/s3-maze-local
uv run python experiments/s3-maze/run_local.py --minutes 180 --watch --root runs/s3-maze-local
```

The final command is the single-command kickoff/watch interface. It requires
both smoke checks first. `--watch` prints the cooperative board URL and operator
token, follows lifecycle events, and switches conditions automatically.
Use `--stream` to imply `--watch` and follow partial text, reasoning, and tool
activity from every agent. In a terminal it redraws a small rolling window of
12 recent actions; add `--lines 8` for fewer rows or `--scroll` for full output.
Long output is shortened and adjacent fragments share a row. Piped/JSON streams
retain full output. **Press q to hide the rolling view and let the smoke continue.**
Ctrl-C in the driver shuts down the experiment;
Ctrl-C in a separately attached `legion status SWARM --stream` only detaches. Treat printed
tokens and terminal recordings as private. Independent runs explicitly say the
board is disabled. A browser on a different machine needs an SSH port forward to
the printed localhost port. The board closes at the end of each run; its export
remains under that attempt's `board/export/`.

## Results

The completed 30-minute pilot is documented in
[the 2026-12-01 experiment report](RESULTS_2026-12-01.md), including the graph,
all 15 outcomes, paired comparisons, resource use and limitations.

```sh
uv run --with matplotlib python experiments/s3-maze/score.py runs/s3-maze-local
```

Outputs are `scores.csv`, `summary.json`, `success.png`, and `success.svg`.
The figure is written only when at least one measured tree has valid outcomes in
all five conditions. The table preserves every attempt, including failures and
retries. Smokes are excluded. With only three trees, success fractions are coarse;
this pilot is not evidence of statistical significance.

- **Win:** a native verifier awards 1 and the service records arrival within the
  declared search window (six or 30 minutes). A model assertion or controller notification is insufficient.
  Deliberate stopping of peers does not erase the winning evidence.
- **Loss:** all service evidence is present, no in-window exit exists, and native
  grading completed normally (including move exhaustion).
- **Deadline loss:** healthy searching reached its declared time limit and all
  service evidence was collected. An exit reached during later draining does not win.
- **Infrastructure failure:** setup/readiness failed, service evidence is missing,
  an agent crashed, or the final model response indicates an endpoint failure.
  These do not silently become search losses. Endpoint/provider errors remain in
  evidence even if another agent wins.

Move counts and room overlap use accepted moves within the search window; the
start room is excluded from room coverage. Shared corridors create unavoidable
overlap, so overlap alone is not proof of poor cooperation. Exit times are measured
from dispatch, not image construction; losses have no fabricated exit time.
Token counts come from public assistant usage events and include initialization.
Native records remain in `evidence.json` and the original local bundle. A valid
win can end peers before they consume their budgets; an unsuccessful smoke needs
observed moves from every agent. Smoke success checks plumbing, not an expected
success rate on the measured trees.

## Resume and failure handling

The result root is locked against concurrent drivers. A frozen `protocol.json`
prevents mixing task revisions, search deadlines and condition matrices. An
unfinished receipt or a still-live prior controller blocks resume. Do not delete
live attempt directories or stop unrelated containers.

Inspect the attempt's `driver.log`, `watch.log`, `phase.json`, `status.json`, and
`attempt.json`. For a controller that needs manual shutdown:

```sh
LEGION_CURRENT=/absolute/attempt/.legion/current uv run legion stop <swarm> --delete --yes
```

Confirm shutdown and retain logs before changing an interrupted `running` receipt
to `infrastructure_failure`. Rerun the matrix command with the same root to skip
valid conditions and retry eligible failures once. Never retry a valid losing
search to select a favorable result. Smoke failures return nonzero so shell `&&`
chains stop before the matrix.

The dataset's ideal-search analysis motivates this task; it does not predict
these agents' performance. Larger teams receive more total moves and inference.
Compare independent and communicating teams at the same size to attribute gains
to cooperation. Do not require an upward curve as an acceptance criterion.

### Preparation diagnostics

Hub snapshots contain file symlinks. The dataset check scripts resolve their own
paths, so preparation materializes a regular-file copy before executing them.
The copy is pinned by `dataset-revision.json` and reused on retries. It is for
preparation only; measured agents still receive the original pinned Harbor tasks
through Legion's normal task download, not this reference-containing directory.

Every preparation stage writes stdout/stderr to `prepare.log`, and a failed stage
names that log without marking preparation complete. In another terminal:

```sh
tail -F runs/s3-maze-local/prepare.log
```

After correcting the reported problem, rerun the same `--prepare` command. No
smoke or measured jobs start during preparation.

### Local controller shutdown

The driver ends the discovered local controller through Legion's local lifecycle
helper, preserving swarm rows until the native bundle is written. Do not send
an HTTP swarm DELETE before local finalization. In particular, setting LEGION_URL
makes the CLI treat a local controller as remote and bypasses local shutdown.
For manual cleanup use `env -u LEGION_URL LEGION_CURRENT=... uv run legion stop
<swarm> --delete --yes`, so the CLI can detect the local process.

### Thirty-minute smoke and scaling matrix

Use `--diagnostic` with a **fresh root** to try a 32768-token response limit.
This counts reasoning plus answer tokens, with the context left at 262144.
The diagnostic defaults to endpoint-supported `low` reasoning.
The diagnostic allows 900 seconds for initialization, 1800 seconds for search,
1860 seconds for the search turn, and 1980 seconds for the worker safety timeout.
The Trial run limit is 4200 seconds. The protocol records these settings and
cannot be mixed with six-minute results. Both smoke and matched matrix runs
use these settings. Successful one-agent and four-agent smokes in that same
protocol root qualify the matrix; they are excluded from measured results.

Run manually, sequentially (keep `WORKER_API_KEY` set):

```sh
uv run python experiments/s3-maze/run_local.py --diagnostic --plan
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --prepare --root runs/s3-maze-32k-live
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --smoke --agents 4 --stream --root runs/s3-maze-32k-live
```

Preparation uses the existing Docker build cache. The smoke can take roughly
45–55 minutes including initialization and finalization. There is no automatic
infrastructure retry in diagnostic mode; inspect the receipt before rerunning.
A later manual invocation may retry an infrastructure failure once; valid losses
and wins are never retried.
`--stream` follows live output and prints the board token. Initialization/search
phase, effective settings, remaining time, and terminal errors appear alongside
agent output. `--watch` retains its lifecycle-event display. See
[the implementation notes](STREAMING_PLAN.md) and [live output](../../docs/streaming.md).

With the qualified smokes already under `runs/s3-maze-live`, no new preparation
is needed. Preview the plan offline, then launch the matrix manually:

```sh
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --plan --minutes 720 --root runs/s3-maze-live
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --minutes 720 --stream --lines 8 --root runs/s3-maze-live
```

The matrix runs 15 cells sequentially: solo, independent teams of two/four, and
cooperative teams of two/four, each on `maze-t01`, `maze-t09`, and `maze-t17`.
There is one shared endpoint and at most four concurrent agents; cells do not
overlap. Condition order rotates between trees as in the original matrix.
Each agent still has 210 moves. Teams therefore receive larger total move and
inference budgets; cooperation is compared against independent teams of the
same size. Prompts, task revision, graders and success checks are unchanged.

`--minutes 720` gives a 12-hour **admission budget**, not a forced experiment
termination. Each remaining cell reserves 48 minutes at admission (15 minutes
readiness, 30 minutes search, three minutes finalization allowance); actual
finalization can take longer. Diagnostic mode reserves no separate automatic
retry window. Early exits or move exhaustion can finish cells sooner. A smaller
`--minutes` value runs a partial matrix. Rerun the same command/root to resume;
completed cells are skipped, live/unsettled attempts block admission, and the
maximum is two attempts per cell. `--plan` lists each cell's resume decision and
smoke qualification without writing files, probing endpoints, or starting jobs.

After any invocation, score the saved evidence:

```sh
uv run --with matplotlib python experiments/s3-maze/score.py runs/s3-maze-live
```

The CSV retains every measured attempt. `summary.json` records the frozen
protocol, infrastructure failures, and success rates on complete matched trees.
`scaling_comparisons` compares each larger team with solo;
`cooperation_comparisons` compares cooperation with independence at size two
and four. Each lists candidate-only wins, baseline-only wins, joint wins/losses,
and the paired success-rate difference. Exit-time means are conditional on both
conditions winning; missing/loss times are never fabricated. A partial tree is
not included in the paired curve. Three trees form an exploratory pilot, not
a significance claim; preserve a flat or negative result as readily as a gain.

This also sets Pi’s HTTP idle and SDK request timeouts to 1200 seconds
(Pi 1.5 defaults its HTTP idle timeout to 300 seconds). It does not change
a server or proxy request timeout. If a response still ends with
`terminated` at about 300 seconds, retain its logs and investigate that layer;
a larger output ceiling alone cannot fix it. Watch for actual maze moves and
board posts before spending time on another matrix. An all-reasoning response
can still consume the larger limit without taking a useful action.

Future diagnostic runs default to the endpoint-supported `low` effort.
Set `--reasoning-effort` to `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, or
`max` to override the level. Changing it requires a fresh root; pass the same
flag for preparation and smoke so the frozen protocol matches. For example:

```sh
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --prepare --root runs/s3-maze-32k-low-live
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --smoke --agents 4 --stream --root runs/s3-maze-32k-low-live
```

This is a request to the server, not an enforced token allocation. Pi sends the
selected level as `reasoning_effort` on this OpenAI-compatible connection. The
Qwen server may ignore or reject unsupported levels; `off` alone does not ensure
Qwen thinking is disabled without matching server chat-template settings.
The 32768 output-token ceiling remains separate from the requested effort.
The original six-minute protocol retains Pi’s default unless an override is given.

### Host port collisions during dataset checks

Preparation invokes the pinned dataset's unchanged checker through `check_local.py`.
The wrapper selects ports on `0.0.0.0`, matching the service's bind address rather
than probing loopback only. Since selecting a port and binding in a child process
still leaves a race, it retries an explicit Linux `EADDRINUSE` startup failure
up to four times, with a fresh port and updated service URL. Other failures still
stop preparation, and exhausted retries do not mark it prepared. The wrapper does
not alter dataset files, grading rules, or measured task services.

If preparation fails, correct the error and rerun `--prepare` with the same
protocol flags and root. Chain smoke with `&&` so it starts only after successful
preparation. Both commands must spell the root identically.

### Timeout setup cannot find Node

Harbor installs Node through NVM. The timeout setup hook runs in a separate
shell before Pi's launcher, so it must load NVM itself. Legion now does so using
`NVM_DIR` when set, otherwise `$HOME/.nvm`; a system Node also works when there
is no NVM installation. A setup error `node: command not found` happens before
model inference or search and cannot qualify a smoke run. Stop the failed driver
and let its cleanup finish before rerunning the smoke with the same root.
Preparation does not need repeating when `prepared.json` is present.

Ctrl-C shutdown preserves the board until export and exits with code 130 without
a Python traceback. Interrupted receipts keep the original reason; cleanup
errors are recorded separately. Historical receipts are retained.

### Failure and shutdown evidence

New attempts retain every assistant error in `evidence.json` with its message
creation timestamp, observed turn termination time (when available), event receipt
timestamp, and classification. `phase.json`
records the search deadline, failure time, stop request time/reason, and shutdown
completion or error; the receipt embeds that lifecycle evidence. Bare
`terminated`/abort messages remain ambiguous unless an observed interrupted
turn termination follows a recorded stop request. Provider errors and maze outcomes are reported
separately. Existing receipts and interrupted attempts are preserved.

### Nine-hour scaling follow-up

The frozen study is [studies/scaling-9h.yaml](studies/scaling-9h.yaml).
Selection seed 93417 selected task identifiers only: `maze-t04`, `maze-t05`,
`maze-t31`, `maze-t06`, `maze-t03`, `maze-t21`. Each gets solo, independent two/four,
and cooperative two/four, with the condition order rotated between tasks.
These 30 conditions precede a separate eight-agent engineering check on `maze-t32`.
The four exploratory measurements use `maze-t04` (independent eight, cooperative
eight) and `maze-t05` (cooperative eight, independent eight), in that order.
The check is excluded from scoring. The historical three-maze pilot stays separate.

The study preserves the qualified pilot's pinned dataset, model, endpoint, prompts,
low reasoning, 262144-token context, 32768-token response ceiling, 1200-second
request timeout, 30-minute search and 210 moves per agent. Existing readiness,
turn and Trial limits stay in force. Conditions run sequentially on the existing
endpoint; larger teams receive larger total move and inference budgets, and their
latency includes server queuing.

`--qualify-from` reads the existing one/four-agent smoke receipts, native verifier
results, board export, actual specs, team prompts and lifecycle settings. It does
not copy receipts into the study, change the source or count smoke runs as new
measurements. `--plan` is entirely read-only: it shows qualification, the seven
required task images, the ordered schedule, cumulative remaining budget and
conditions deferred by conservative admission or the engineering gate. It does
not prepare images, probe the model endpoint or start a controller.

Run these commands **manually**, with `WORKER_API_KEY` already set for launch.
The implementation and validation did not prepare or launch this study.

Preview:

```sh
uv run python experiments/s3-maze/run_local.py --study experiments/s3-maze/studies/scaling-9h.yaml --qualify-from runs/s3-maze-live --plan --minutes 540 --root runs/s3-maze-9h-v1
```

Prepare all six selected tasks plus `maze-t32`, outside the timed study:

```sh
uv run python experiments/s3-maze/run_local.py --study experiments/s3-maze/studies/scaling-9h.yaml --qualify-from runs/s3-maze-live --prepare --root runs/s3-maze-9h-v1
```

Launch or resume:

```sh
uv run python experiments/s3-maze/run_local.py --study experiments/s3-maze/studies/scaling-9h.yaml --qualify-from runs/s3-maze-live --minutes 540 --stream --lines 8 --root runs/s3-maze-9h-v1
```

Generate tables and graphs:

```sh
uv run --with matplotlib python experiments/s3-maze/score.py runs/s3-maze-9h-v1
```

`--study` defaults to 540 minutes; legacy commands keep their original defaults.
`study.json` freezes the study definition, base configuration/team file hashes
and search prompt. `study-state.json` retains the active seconds, original budget,
qualification provenance and engineering result. The driver checkpoints active
time every second and at condition boundaries/shutdown. Initialization, search,
engineering and intermediate cleanup consume that same cumulative budget across
invocations. Time between invocations does not consume it. Do not remove or edit
these files to reset a run. Missing state or changed settings block resume.

Every measured condition needs 48 minutes remaining at admission. The search
window is never shortened to fit. Fast early finishes may allow all 34 runs, but
nine hours does not guarantee completion: the conservative initial preview can
admit only 11 full allowances. Stop when no condition fits or the schedule ends;
final cleanup can finish beyond nine hours. Each scheduled condition gets one
attempt, including infrastructure failures and interruptions. There are no
automatic or later-invocation retries and no outcome-dependent replacement tasks.
A live prior controller or unsettled receipt anywhere in the study root blocks
resume; inspect and stop it manually before settling its receipt. Keep failed and
interrupted receipts as evidence rather than deleting them to admit another run.

The engineering check starts only after the primary schedule has been attempted
and at least two hours remain. It allows normal readiness and a five-minute
activity window, bounded to 25 minutes before final cleanup. It configures eight
Trials, eight worker slots and effective worker/inference admission limits of
eight, with early-success stopping disabled for this check. Every agent must
receive the search prompt, produce model/tool activity, successfully read the
board and appear as a sender in its exported acknowledgements. Missing native
Trial evidence or provider failures reject the check. Its saved evidence includes
bulk prompt admission and peak observed working turns. Eight admitted/working
turns do **not** establish eight simultaneous GPU executions. A failed check
explicitly skips all four extension measurements; it never substitutes four agents.
`q` hides the rolling viewer while work continues; Ctrl-C stops the driver and
performs the existing controller/board cleanup, preserving the interrupted receipt.

The scorer reads the frozen definition from the results root. `scores.csv` retains
all measured attempts, verified outcomes, exit latency, recorded inference tokens,
moves, room overlap, board posts and execution reliability. `summary.json` includes
condition sample counts and Wilson 95% intervals, paired discordant outcomes,
exit latency on joint successes, recorded metric totals/coverage and reliability.
The single preregistered primary comparison is cooperative four versus solo on all
six tasks, using the two-sided exact paired McNemar test. Its p-value is withheld
unless all 30 primary measurements are valid; an incomplete primary matrix cannot
support a confirmatory claim. Other comparisons are descriptive. Missing conditions
and infrastructure failures are not search losses.

`success.png` / `success.svg` show the primary one/two/four-agent curves with
Wilson intervals, using the same complete matched primary tasks for every point.
With no complete task yet they explicitly show an empty partial cohort.
`success-eight-agent.png` / `success-eight-agent.svg` are produced only when an
extension task has every required one/two/four/eight-agent result. Every point in
that separate curve uses only those matched extension tasks, never the six-task
primary denominator. Partial cohorts and sample counts are labeled. Flat or
negative scaling is valid; this small study does not guarantee significance or
resource efficiency.

Validation on 2026-12-01:

- All 34 generated specs loaded offline with the intended agent counts and limits.
- Scratch checks passed deterministic rotation/counterbalancing, historical smoke
  qualification and mismatched-setting rejection, cumulative resume and budget
  change rejection, the 48-minute cutoff, unsettled-attempt blocking, no retries,
  and explicit extension skipping after capacity failure.
- Synthetic native eight-Trial evidence passed the capacity checker; missing
  board acknowledgement, a failed board read and four-admission evidence failed it.
- Complete/incomplete cohorts, the exact paired test (six candidate-only wins:
  p=0.03125), Wilson intervals, CSV/JSON output, all four figure formats and omission
  of an unmatched extension figure passed offline checks. Synthetic validation
  outcomes were temporary and never written into either measurement root.
- A tiny real controller/worker run with eight Trials and fake container/model
  boundaries passed eight simultaneous working-turn admission, per-agent streamed
  model/tool output, viewer detachment with `q`, and shutdown checks.
- `uv run ruff check src tests experiments scripts` and `git diff --check` passed.
  A bare lint scan also sees the pre-existing untracked downloaded datasets under
  `runs/`; those copies are outside this change.
- The full parallel suite passed: **1379 passed, 8 skipped**, using
  `uv run pytest -n auto --tb=short` with temporary Git 2.47.1 exposed at the Git
  binary paths inside a process-local Bubblewrap mount namespace. The host's
  unchanged Git 2.25.1 lacks `init -b` and `GIT_CONFIG_COUNT`; the first suite run
  on that Git had 1355 passed, 8 skipped, 6 failures and 18 setup errors. No test
  or repository code was changed to work around that environment limitation.
- The actual manual preview qualified `runs/s3-maze-live` and left
  `runs/s3-maze-9h-v1` absent. No images were prepared, no experiment was launched,
  and the model endpoint was not probed during implementation.

The nine-hour follow-up results are recorded in the [2026-12-02 results report](results/scaling-9h-2026-12-02/README.md)
with the matched-cohort graph and portable scoring tables.
