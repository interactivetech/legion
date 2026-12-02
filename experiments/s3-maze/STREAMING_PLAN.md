# Live agent output plan and latest maze smoke findings

Updated 2026-12-01. The live-output implementation is now present; the historical
findings below remain evidence from earlier runs. Experiment launches remain
manual: do not launch jobs on the user's behalf.

## What happened in the latest smoke

The latest saved attempt is `runs/s3-maze-local/maze-t32-cooperative-n4-r1`.
Its receipt reports `infrastructure_failure`, with about 620 seconds of total
elapsed time, including initialization and shutdown. The underlying Legion result
is `completed`; that describes run finalization, not maze success.

All four agents have verifier evidence, reward zero, and **zero maze moves**. The
exported message board is empty. This smoke did not qualify, and it provides no
evidence about scaling benefits.

The saved Pi logs explain part of the inactivity:

| Agent | Observed behavior |
|---|---|
| agent-001 | Completed an assistant response in about 31 seconds, used tools successfully, then a later call ended after about 300 seconds with `errorMessage: terminated`. |
| agent-002 | One call ended after about 301 seconds with `terminated`; a later response took about 82 seconds and invoked tools successfully. |
| agent-003 | No completed assistant message appears in its saved `pi.txt`; this alone does not establish whether the server was generating. |
| agent-004 | Spent about 360 seconds producing 16,384 output tokens, all reported as reasoning, and ended with `stopReason: length`. |

Board reads returned successfully in roughly half a second. Other simple shell
commands also returned successfully. The evidence therefore does not identify a
broken message board as the cause. At least one agent consumed essentially the
entire six-minute search window reasoning without making a move.

The model preflight passed in about 3.8 seconds. That proves a small tool exchange
worked; it does not establish sustained performance with four concurrent agents.
Long reasoning, request timeouts, server queueing, and cancellation can all matter.
These logs do not establish GPU saturation or a specific endpoint outage.

### Error classification needs better evidence

`maze_analysis.py` currently treats an agent's last assistant `stopReason: error`
as a provider error without examining the error message or shutdown timing. The
latest attempt lists agent-001 under `provider_errors` for that reason.

`terminated` by itself does not distinguish a transport timeout, SDK abort, or
intentional run shutdown. The approximately 300-second calls are a reason to trace
the request timeout, but not proof of its source. Earlier errors can also disappear
from this summary when a later response succeeds.

Preserve the original receipt. A future classifier should record individual errors
and their timestamps, search deadline, stop request time and reason, and observed
turn termination. Label ambiguous failures explicitly; only identify expected
deadline cancellation when lifecycle evidence supports it. Report maze outcome and
execution reliability separately.

## How this changes the plan

Keep the streaming design, but put failure diagnostics and a useful cooperative
smoke before the scaling matrix. Live output will show whether agents are reasoning,
calling tools, or silent; it will not itself improve task performance.

Do not silently change the benchmark's time limit, reasoning settings, or prompt as
part of adding a viewer. If those need tuning, use a separate documented protocol
and output root so the resulting runs remain comparable.

## Intended user interface

- Add `legion status SWARM_OR_AGENT --stream`. Streaming implies follow mode;
  Ctrl-C detaches the viewer without stopping agents.
- Support readable interleaved output with agent labels and `--json` for structured
  deltas. Reject combining `--stream` with the existing `--events` view.
- Include model-emitted reasoning by default, with `--no-reasoning` to hide it in
  the viewer. Display only content the model actually supplies.
- Show incremental assistant text, reasoning, tool calls, tool results, lifecycle
  notices, and explicit buffer-gap/reset notices. Show a truthful waiting indicator
  when no output has arrived, without claiming the model is actively generating.
- Add `--stream` to the maze runner; it implies `--watch` and follows successive
  attempts. Existing `--watch` retains its current event display.
- Initially support Pi on Docker and Podman. Explicitly report unsupported harnesses
  and environments, including Codex, Claude Code, E2B and HF sandbox.

These flags are available in this checkout. Existing workers/Trials must already
run the instrumented code; attaching a viewer does not restart agents.

## Implementation approach

### 1. Capture incremental Pi events

The pinned Harbor Pi launcher filters out `message_update` records before writing
`pi.txt`. Legion's `TurnServer._turn` then emits completed messages after the
harness call returns. Tailing today's durable events cannot provide token streaming.

Implement a Legion-owned Pi relay through `LegionPi`, without modifying `.venv` or
copying the whole Harbor adapter. Capture the incremental events before filtering,
while preserving existing `pi.txt`, exit behavior, session parsing, and usage
accounting. Normalize deltas, cumulative snapshots, and tool updates without
duplicating their content.

Each newly instrumented Trial maintains a bounded 4 MiB live ring, even without an
attached viewer, so attachment can start during a turn. Read mounted output directly
where available; otherwise use bounded offset reads through the Docker/Podman
environment interface. Do not repeatedly download an entire growing file.

Old Trials that discard incremental updates cannot acquire true streaming merely
by attaching a new viewer. Explain that limitation without restarting them.

### 2. Add a transient delivery channel

Keep live deltas separate from durable event batches, checkpointed sessions, and
token accounting. Exclude the live spool from checkpointing and bucket sync.

Implemented authenticated routes (operator tokens only; scoped agent tokens are refused):

- `POST /swarms/{swarm}/live/subscriptions`
- `GET /swarms/{swarm}/live/subscriptions/{id}` for cursor-based long polling
- `DELETE /swarms/{swarm}/live/subscriptions/{id}`
- `GET /workers/{id}/live/subscriptions`
- `POST /workers/{id}/live/output`

Use the existing controller authentication and worker incarnation checks. Scoped
agent credentials must not gain access to unrelated agents. Validate that a worker
owns the agents whose output it publishes.

Use a 30-second renewable viewer lease, at most 15-second long polls, and publish
batches about every 250 ms while subscribed. Bound controller storage to 8 MiB per
swarm with a 60-second TTL. Include epoch, sequence, time, worker incarnation,
agent, Trial, turn, event kind, and payload in records.

Slow viewers must never block inference. Buffer rollover yields explicit gaps;
reconnections deduplicate sequences; controller restarts produce a reset/new epoch.
Lease expiry stops publication. Reader or viewer failures must not fail agent turns.

### 3. Add CLI and maze integration

Implement attach, detach, reconnect, agent filtering, JSON output, terminal control
character sanitization, and the reasoning display toggle. Keep live deltas visually
distinct from final messages and avoid rendering both as duplicate text.

Wire the maze runner to the same CLI capability, rather than building an
experiment-only log protocol. Preserve results, prompts, deadlines, and grading.
Record failure provenance described above alongside the existing run evidence.

## Validation and manual experiment sequence

For core streaming changes, add focused public-surface regression coverage with
real Legion objects; fake only external model servers and container boundaries.
Cover incremental output before turn completion, mid-turn attachment, detach and
reconnect, multiple viewers, reasoning filtering, ordering, bounded buffers and
gaps, authorization, worker replacement, controller reset, cleanup, unsupported
backends, and unchanged completed-message/usage accounting. Use fixtures matching
the pinned Pi event format. Do not add experiment-specific tests by default.

Run relevant tests while iterating, then `ruff check` and the full parallel pytest
suite before pushing implementation. Report unrelated environment failures explicitly.
For this Markdown-only change, `git diff --check` is sufficient.

After implementation, provide commands for the user to run, in this order:

1. A tiny streamed single-agent smoke: attach mid-turn, detach, and reattach.
2. A streamed four-agent cooperative smoke: verify actual maze moves from every
   agent, or a verified win; inspect board activity and the failure timeline.
3. If reasoning still consumes the search window, inspect the effective request
   timeout, generation limits, and server-supported reasoning controls. Try one
   documented change at a time in a separate protocol/root. Confirm its effect in
   the actual request and output rather than assuming a client setting is honored.
4. Run the scaling matrix only after the smoke qualifies. Analyze matched valid
   conditions and report failures separately from maze losses.

No experiment, server probe, container build, or model job is automatically launched
by saving this plan. Browser dashboards, permanent delta archives, support for all
harnesses, and automatic benchmark tuning remain outside this implementation.

## Evidence locations

- Latest receipt and summary: `runs/s3-maze-local/maze-t32-cooperative-n4-r1/attempt.json`
  and `evidence.json`.
- Its receipt's `bundle` field identifies the native result directory; individual
  Pi logs are under `agents/_harbor/<agent>/trials/<trial>/agent/pi.txt` there.
- Board export: `runs/s3-maze-local/maze-t32-cooperative-n4-r1/board/export/board.jsonl`.
- Earlier qualifying single-agent loss:
  `runs/s3-maze-local/maze-t32-solo-n1-r1` (210 moves, no exit).
- Relevant code: `src/legion/harbor/agent.py`,
  `experiments/s3-maze/run_local.py`, and `experiments/s3-maze/maze_analysis.py`.


## December 1 update: output-budget diagnostic

The runner now supports `--diagnostic` for a separate smoke protocol: 32768
combined output tokens, 30-minute search, 31-minute search turn, 33-minute worker
safety timeout, and 15-minute readiness barrier. See README.md for manual commands.
The new `inference.max_output_tokens` field sets Pi's model `maxTokens`; Pi 1.5.0
uses that as its default response ceiling, reduced to fit estimated context.
This diagnostic change preceded live streaming. It does not establish the cause
of every historical 300-second `terminated` response.

Inspecting Pi 1.5.0 revealed a 300000 ms default HTTP idle timeout, matching
observed abort timing. The diagnostic now also sets
`inference.request_timeout_seconds: 1200`, merged into Pi settings for both HTTP
idle and provider SDK request timeouts. This is a plausible client-side cause,
not proof that all observed aborts originated there.

The first diagnostic used `reasoning_effort: minimal`. Future diagnostic runs
default to endpoint-supported `low`; old protocol files and receipts remain unchanged. `--reasoning-effort` makes it configurable and freezes the selection in
`protocol.json`; changes require a new result root. Server support is still
required for the requested level to change Qwen's actual reasoning behavior.

## Implemented delivery and manual validation

LegionPi inserts a Legion-owned Node relay immediately before Harbor 0.25's
`message_update` filter. Both the relay and remote reader initialize NVM. The relay
passes the original lines onward, normalizes text/thinking deltas, cumulative
snapshots and tool updates, and keeps at most 4 MiB/2048 immutable record files.
Mounted reads and remote cursor reads return at most about 128 KiB per read. The
spool is outside sessions/workdirs, removed after calls, and never bucket-synced.
Adapter rings retain at most 4 MiB for 60 seconds per agent.

Workers publish about every 250 ms with viewers and refresh leases every 2 s.
Controller rings retain at most 8 MiB for 60 s per swarm; viewer leases last 30 s,
long polls at most 15 s. Multiple viewers have independent cursors. Epoch changes
and source replacement are explicit; overflow emits gaps. Reader/transport
failures have their own notices and cannot change usage or completed messages.

`legion status SWARM --stream --agent NAME --json --no-reasoning` supports
filtered structured viewing. A standalone Ctrl-C releases that viewer's lease.
`run_local.py --stream` implies watch and retains driver shutdown semantics.
New lifecycle evidence records failure and stop timestamps without rewriting
historical receipts. Browser dashboards and other harnesses remain outside scope.

No experiment, model probe or image build was launched during implementation.
The remaining manual smoke sequence uses a fresh protocol root:

```sh
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --prepare --root runs/s3-maze-live
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --smoke --agents 1 --stream --root runs/s3-maze-live
uv run python experiments/s3-maze/run_local.py --diagnostic --reasoning-effort low --smoke --agents 4 --stream --root runs/s3-maze-live
```

Attach/detach a second viewer during search to check real model increments.
Diagnostic limits remain 32768 output tokens, a 1200 s request/idle timeout, and
a 30-minute search window. Diagnostic smokes do not qualify a six-minute matrix.

## Implementation validation (2026-12-01)

- `uv run ruff check --exclude runs` and `git diff --check`: pass. Plain Ruff
  also scans existing untracked downloaded datasets under `runs/`; those files
  have unrelated lint errors and were left untouched.
- Focused controller, worker throttle, adapter, Pi setup and streaming checks:
  **129 passed**. The final standalone CLI viewer extension was then checked
  with `uv run pytest tests/test_streaming.py -q`: **10 passed**, including four
  active agents, a second CLI viewer, reasoning filtering, and Ctrl-C detach.
- `uv run pytest -n auto -q`: **1353 passed, 8 skipped, 6 failed, 18 errors**.
  The six failures reproduced in a detached worktree at the pre-implementation
  commit `46f365a`:
  `test_other_repositories_go_through_harbor`, `test_apply_sends_its_git_source`,
  `test_update_ref_applies_the_committed_folder`,
  `test_bootstrap_installs_legion_with_the_shipped_pins`, and both parameterizations
  of `test_harbor_worker_runs_on_the_node_with_the_jobs_own_podman`.
- Git on this machine is **2.25.1**. Git-backed setup and source tests call
  `git init -b main`, which exits 129 with `unknown switch b`; this also blocks
  18 fixtures in `test_hf_repo.py`, `test_world.py`, and `test_workspace_v2.py`.
  Bootstrap/Slurm tests additionally fail their credential-helper password
  assertions. These are existing environment failures; no Git, credential,
  dataset or test-gating changes were made to bypass them.

At this checkpoint, the approved plan required passing checks before pushing.
Implementation was committed locally, preserving the three earlier local commits;
push was blocked until these baseline checks passed. No experiment, endpoint probe or image build
was launched.

## Thirty-minute matched matrix enabled

The diagnostic protocol now supports the 15-cell scaling/cooperation matrix
without changing its frozen settings. Existing qualifying smokes in
`runs/s3-maze-live` are reused; `maze-t32` remains excluded from scoring.
`--diagnostic --minutes 720 --stream --lines 8` admits cells sequentially under
a 12-hour budget, with no automatic retry reserve. The offline `--plan` now
includes the exact matrix, preparation/qualification state, admission allowances
and resume decisions. Paired success comparisons separate team-size gains
from cooperation at the same size. See README.md for launch and score commands.
No matrix, model probe or build was launched while implementing this support.

Matrix validation: all 15 generated files pass real `Spec.load` with identical
limits and the expected task/team/resource settings. Offline admission/resume
checks cover budget deferral, manual retry, completed losses, unsettled receipts,
retry limits and protocol mismatch. Paired-scoring checks cover joint success,
discordant outcomes, missing comparisons and mixed search windows. Existing
preparation/protocol/smoke receipts remain byte-for-byte unchanged. Lint passes;
the full parallel suite retains the known Git environment blockers.

The matrix readiness plan reports both existing smokes qualified and all 15 cells
pending. Streaming regression coverage passes (11 tests). The full suite is
still blocked by the previously reproduced Git/credential-helper failures; one
parallel run also hit the previously observed gateway-usage timing failure,
which passes in isolation. No tests were gated or weakened for these blockers.

## Completed pilot report and publication validation

The completed 15-cell matrix is documented in [RESULTS_2026-12-01.md](RESULTS_2026-12-01.md),
with the graph and aggregate evidence preserved under `results/2026-12-01/`.
Four-agent cooperation won 3/3 mazes; the report also preserves the weaker
two-agent outcome, latency/resource comparisons and the three-maze limitation.

Publication checks passed: **1379 passed, 8 skipped** in the full parallel suite,
plus Ruff with the existing untracked `runs/` datasets excluded. The system Git
remains 2.25.1. For validation, Git 2.47.3 was built under `/tmp` and temporarily
bound over `/usr/bin/git` inside a Bubblewrap mount namespace. This resolves the
old Git's unsupported `init -b` and environment credential-config behavior in
tests without changing repository tests, host Git, global configuration or
dependencies. The six previously failing checks also passed in isolation there.
No new experiments, endpoint probes or container builds were run to publish
this report.
