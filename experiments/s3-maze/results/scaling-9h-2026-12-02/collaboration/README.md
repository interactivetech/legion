# Message-board collaboration audit — s3-maze, 2026-12-02

The saved run supports a partial **post → exposure → decision → action → outcome**
audit. It shows both useful information transfer and failures after information
was received. Board volume alone does not measure effective collaboration.

This is an observational follow-up to the [study results](../README.md), covering
12 cooperative runs (six two-agent and six four-agent teams, 36 agent slots).
Historical pilot and smoke attempts are excluded. Independent teams provide six
matched mazes at each size for descriptive comparisons. No new experiment or
model request was launched for this audit.

## What the existing evidence can establish

| Requested measure | Result or available evidence | Limit |
|---|---|---|
| Per-post readership | 75 of 132 in-window posts appeared in at least one captured peer tool result; 97 distinct post/peer pairs | Lower bound on delivery, not comprehension; hidden script polling is missing |
| Agent participation as readers | 19/36 cooperative agent slots received at least one observed peer post | Agent slots are counted separately per run; absence of captured exposure does not establish no reads |
| Adoption | Explicit peer attribution and matching behavior in reviewed traces | No complete or automatically validated adoption rate |
| Adoption success/failure | One reviewed branch-allocation response and one failed recovery after explicit information use | Three illustrative cases were selected for inspection, not randomly sampled or exhaustively annotated |
| Score improvement | Cooperative versus independent: 3/6 versus 2/6 wins at size two; 4/6 versus 2/6 at size four | Run-level association; binary terminal reward cannot allocate score gains to individual posts |
| Replication versus synthesis | Zero exact-text copies following observed peer exposure; one reviewed multi-source synthesis | Exact copies are a narrow measure; semantic repetition and synthesis rates are not estimated |
| Contributor concentration | Per-run posting and peer-delivery HHI, normalized HHI and largest-author share | Posting dominance is not demonstrated leadership or influence |
| Avoided duplicate work | Observed room/edge overlap and initial branch allocations | Work that would have occurred without communication is unobserved |
| Communication cost | Posted bytes, captured page bytes, direct-tool durations and whole-run model usage | No reliable board-only token/dollar bill or total polling count |
| Causal contribution to performance | Process traces identify plausible mechanisms and failure points | The existing runs do not identify per-message causal effects |

## Readership and observability

The board exports contain **147 posts**. **132** were posted between search start
and the earlier of the recorded stop request or 30-minute deadline. The remaining
15 are late posts from `maze-t05`, cooperative two, during cleanup after its search
deadline. They are retained in the all-exported-post count and excluded from the
in-window analysis; this explains the difference from the original scorer's 147.

Captured tool results contain **52 complete board pages**, of which **20** are
empty direct-read pages. Posts are matched to the board export by ID and body,
including the compact `#id sender: body` format. Repeated deliveries to the same
recipient count once for per-post readership. Self-reads are recorded separately.

The 75 posts with an observed peer reader are **56.8% of the 132 posts**. The 97
observed unique post/peer deliveries are compared with 232 structural possibilities
(each post times other team members). This is a maximum structural denominator,
not an uptake-rate estimate: peers can already be finished, out of moves or stopped.
Terminal messages may have little opportunity to be read.

Some agents ran board reads inside generated shell/Python scripts. The board
SQLite databases have no populated `channel_reads` rows and their audit tables
have no per-read records for these runs. Unprinted script reads therefore cannot
be reconstructed from the retained board state. Tool results containing complete
pages establish that content was delivered into model context; scripts can also
consume content without returning it to the model. These channels are different.

Controller event receipt timestamps are often batched during session import.
This audit uses Pi message timestamps for exposure/reference ordering, board
creation timestamps and native move timestamps. These are observational timestamp
proxies, not precise cognition times; assistant message timestamps mark creation
rather than completion of generation. There were no negative post-to-observed-
exposure delays in the recovered data.

| Maze | Agents | Outcome | In-window posts | Posts with observed peer reader | Distinct post/peer deliveries | Largest author's post share | Normalized posting HHI |
|---|---:|---|---:|---:|---:|---:|---:|
| maze-t03 | 2 | loss | 5 | 3 | 3 | 60.0% | 0.040 |
| maze-t03 | 4 | loss | 11 | 9 | 20 | 27.3% | 0.008 |
| maze-t04 | 2 | win | 3 | 0 | 0 | 66.7% | 0.111 |
| maze-t04 | 4 | loss | 9 | 7 | 17 | 33.3% | 0.012 |
| maze-t05 | 2 | deadline_loss | 36 | 27 | 27 | 72.2% | 0.198 |
| maze-t05 | 4 | win | 4 | 4 | 5 | 25.0% | 0.000 |
| maze-t06 | 2 | win | 1 | 0 | 0 | 100.0% | 1.000 |
| maze-t06 | 4 | win | 10 | 8 | 8 | 70.0% | 0.360 |
| maze-t21 | 2 | win | 1 | 1 | 1 | 100.0% | 1.000 |
| maze-t21 | 4 | win | 11 | 0 | 0 | 54.5% | 0.251 |
| maze-t31 | 2 | loss | 36 | 15 | 15 | 91.7% | 0.694 |
| maze-t31 | 4 | win | 5 | 1 | 1 | 60.0% | 0.253 |

Normalized HHI is `(sum(author_share²) − 1/N) / (1 − 1/N)`, with all N team slots
in the denominator, including non-posters: zero indicates equal posting shares;
one indicates a single author. Recipient delivery credit is also stored per
source author in the JSON. It measures observed distribution, not adoption.

![Captured post readership and cross-agent exploration overlap](utilization.png)

More posts did not ensure success. For example, cooperative two on `maze-t31`
posted 36 times and lost, while cooperative two on `maze-t06` posted once and won.
This comparison itself is confounded by task difficulty and stopping time; it is
not evidence that posting less improves performance.

## From exposure to behavior: three reviewed cases

These cases are illustrative and manually reviewed against the exported posts,
non-thinking assistant text/tool arguments and native move logs. They are not an
exhaustive coding of every message or a denominator for an adoption success rate.
Event IDs and assertions are retained in [reviewed-cases.json](reviewed-cases.json).
Post IDs are local to a run.

### 1. Acknowledged allocation followed by a matching initial action

On `maze-t31`, cooperative four:

1. `agent-004` posted claim **#1** for branch `R8101` from `R2357`.
2. A tool-result page exposed that post to `agent-003` about **39.8 seconds** after
   search start (event `ad3eddd6`).
3. `agent-003` then posted **#3**, claiming `R6432`, acknowledging that
   `agent-004` had `R8101`, and requesting that someone take `R9982`.
4. Its first verified move entered `R6432`, about **601.1 seconds** after search
   start. The team eventually won.

This supports a specific allocation response consistent with using a peer's
claim. It does not show that the response caused the win: `agent-002`, which
found the exit, still entered `R8101`, as did `agent-004`. The team had both a
coordination response and duplicated branch allocation. One peer began no moves
before the team's early success stopped the run.

### 2. Explicit information use, followed by failed execution

On `maze-t03`, cooperative four, all four agents' first verified moves entered
`R1157`. Later, `agent-002` posted **#7**, reporting exhaustion in that branch and
claiming that the exit must be in `R9899` or `R7288`.

`agent-003` received the report in event `2c2d3abe`, roughly **1109.2 seconds**
after search start. Its next assistant response (`f2c462f0`) explicitly attributed
its new plan to `agent-002`'s report. It generated a recovery script to return to
the start, avoid `R1157` and explore `R9899`.

The native moves show it spent **all 180 remaining moves** without reaching
`R9899`, ending at `R4470`. The team lost. Its script also initially mishandled
compact board messages as dictionaries; the agent recognized and repaired that
parsing error earlier in the run.

This is stronger evidence of information use than a read count, but demonstrates
why adoption and successful execution must be scored separately. The peer's claim
of exhaustive branch coverage is not independently established merely by reading
or repeating it. The later visit to a posted dead-end room is not successful
adoption of an instruction to avoid that region.

### 3. Multi-source synthesis too late to act

On `maze-t04`, cooperative four, `agent-003` received reports **#5, #6 and #7**
from three different peers. Its final post **#9** combined their dead-end reports
with its own remaining frontier (`R2203 → R7634`). The content and prior delivered
pages support a multi-source synthesis example rather than an exact repost.

However, every agent had already spent all **210 moves** before #9 was posted,
and #9 has **no observed peer reader**. The team lost. The consolidation also
strengthened a peer's unsuccessful 210-move search into a claim of full mapping;
exhaustiveness was not verified by that evidence. Synthesis can be late or
miscalibrated even when it combines several contributors.

## Automated follow-up candidates are not adoption labels

Among the 97 observed post/peer pairs, **70** had a later assistant text/tool
argument containing a room named in the post. **Three** had a later visit to a
posted room that was absent from that recipient's earlier native move history.
These are deliberately broad candidates in [followups.csv](followups.csv), not
70 adoptions or three successful adoptions. Root rooms, common door names,
previously planned code, direct claims and warnings to avoid rooms can all
produce lexical matches. One such room-visit candidate is the failed recovery
above. Direction and intent require annotation.

No exact-text copies after observed peer exposure were detected. That says
nothing definitive about semantic replication, reused plans or repeated claims;
those can change words or add a sender prefix. The reviewed synthesis example
establishes existence, not a synthesis frequency. Contribution, propagation,
correctness and execution should remain separate labels.

## Duplicate exploration and outcome associations

For each agent, construct the set of unique successfully visited rooms, excluding
the start. Cross-agent room overlap is
`(sum of agent set sizes − size of team union) / sum of agent set sizes`.
Within-agent backtracking is not counted by this metric. Undirected-edge overlap
and first-branch allocations are also recorded in the JSON.

| Condition | Excess cross-agent room entries | Sum of agent-unique rooms | Overlap |
|---|---:|---:|---:|
| independent 2 | 34 | 677 | 5.0% |
| cooperative 2 | 31 | 785 | 3.9% |
| independent 4 | 717 | 1825 | 39.3% |
| cooperative 4 | 288 | 1236 | 23.3% |

Each row pools the same six mazes for that team size. Cooperative four had lower
observed overlap and more wins than independent four. This is consistent with
useful coordination in some runs, but does not identify avoided duplicate work:
shared corridors can be necessary, different random trajectories have different
overlap, and a win stops peers early. Successful teams therefore have less time
to post, read or duplicate exploration. This audit additionally stops at recorded
stop requests, so its move-set totals can differ slightly from the original
scorer, which retained in-window cleanup moves until the nominal deadline.

Same-size cooperative versus independent success differences were **+1/6** at
size two and **+2/6** at size four. These are descriptive paired study results,
not per-message score improvements. The broader primary matrix remains incomplete
because the original solo `maze-t03` measurement was invalid. No confirmatory
primary claim or new causal significance test is added here.

## Communication cost

Within the audit window, posted message bodies total **12,571 UTF-8 bytes**.
Recovered board pages total **32,605 bytes** when serialized as JSON, including
metadata and repeated deliveries. These are content-volume measures, not actual
wire bytes or tokenizer counts.

There are **45** identifiable standalone read-tool results and **19** standalone
post-tool results. Their reported durations sum to **28.174 seconds** for reads
and **11.076 seconds** for posts. The other posts and reads can be inside scripts.
These sums exclude hidden calls and can overlap across agents, so they are not
wall-clock communication overhead. A captured page printed from a script can be
observable even when individual calls inside it cannot be timed.

Whole-run recorded model tokens are available by condition in the original
[summary](../summary.json) and per run here. Exact board-only tokens or dollars
cannot be recovered: a single response can plan navigation, generate a script,
read reports and write a post, and reread messages can affect later context costs.
Assigning that whole response to communication would be an arbitrary allocation.

## What would establish causal links in a follow-up

The current independent/cooperative conditions bundle communication availability
with coordination instructions and stochastic search. Associations between
posting/reading and wins are also affected by task difficulty, available moves,
script bugs and early success. No unobserved counterfactual is supplied by a
post-to-move timeline alone.

A useful next study would hold prompts, model, per-agent budgets and tasks fixed,
randomize board delivery policies across repeated team runs, and record the policy
assignment before search. Team-level randomization avoids treating interacting
agents or messages as independent samples. Compare verified success, latency,
coverage, overlap and cost at equal team size. A message-level intervention would
need explicit handling of spillovers and subsequent messages; simple retrospective
message deletion would not recreate the alternate trajectory.

Telemetry should record every board read at the service/tool boundary, including
script calls: requester, returned post IDs/versions, request/completion times,
filters/cursor, byte counts and failures. Record structured claims, supporting
post IDs, intended action and actual native action IDs for adoption review.
Separately annotate claim correctness, attempted adoption, successful execution,
replication, synthesis and stopping/budget constraints. Validate annotation against
traces; a model's self-reported adoption or success is not sufficient evidence.

This would make readership complete, adoption auditable and communication-policy
effects experimentally identifiable. Actual avoided work and per-post causal
score credit remain counterfactual quantities requiring an intervention or a
validated replay design, rather than inferred credits for every post in a win.

## Artifacts and reproduction

- [collaboration.json](collaboration.json): definitions, per-run metrics, totals
  and hashes of source board exports.
- [runs.csv](runs.csv): run-level measurements for the 30 primary attempts.
- [posts.csv](posts.csv): all 132 in-window posts, readers and concentration inputs.
- [pages.csv](pages.csv): 52 recovered page deliveries and source event IDs.
- [followups.csv](followups.csv): broad lexical/move candidates for manual review.
- [reviewed-cases.json](reviewed-cases.json): the three illustrative process traces.
- [PNG](utilization.png) / [SVG](utilization.svg): exposure and overlap figure.

The audit reads saved local evidence and makes no endpoint requests:

```sh
uv run --with matplotlib python experiments/s3-maze/collaboration.py runs/s3-maze-9h-v1 --output experiments/s3-maze/results/scaling-9h-2026-12-02/collaboration --plot
```

The manual annotations in `reviewed-cases.json` and this report are separate from
automatically generated candidates. The command regenerates metric tables and
figures, not those manual interpretations. No private thinking, credentials or
agent workspaces are copied into these artifacts.

## Validation

On 2026-12-02, offline scratch checks passed JSON page recovery, compact/full page
matching against retained posts, duplicate delivery aggregation, timestamp ordering,
exclusion of script definitions from standalone-call cost, and concentration
normalization. They reconciled 132 posts, 52 pages and 97 distinct peer deliveries.
The three reviewed cases were checked against source posts, event IDs and native
moves, including the 180 remaining moves in the failed recovery and exhaustion of
all agents before the final synthesis. Artifact links, SVG XML and figure layout
were checked. Source lint and `git diff --check` passed. The full parallel suite
passed with **1379 passed, 8 skipped**, using the same temporary Git 2.47.1 mount
namespace described in the [study validation notes](../../../README.md).

## Plain-English guide to the tables

An **agent** is one AI teammate. A **post** is one message it writes on the shared
board. A **run** is one team's attempt at one maze. A **peer** is another agent
on that team. Receiving a post does not establish that the agent understood or
used it. If the saved logs do not show receipt, whether it was seen is unknown.

### “What the existing evidence can establish” table

- **Requested measure:** the question we wanted to answer about collaboration.
- **Result or available evidence:** what the saved posts, responses and maze
  moves let us measure or demonstrate.
- **Limit:** what we cannot conclude from that evidence, or what is missing.

### Per-maze message-board table

**Every row in this table is a cooperative team.** These agents could use the
board and were instructed to coordinate. Independent teams had no board; they
appear in the later exploration-overlap table.

- **Maze:** the task name, such as `maze-t03`. Matching names mean teams searched
  the same maze layout.
- **Agents:** the number of agents on that cooperative team. `2` means two
  teammates; `4` means four.
- **Outcome:** `win` means at least one agent reached the verified exit. `loss`
  means the attempt finished without finding it. `deadline_loss` means the
  search reached its time limit without finding the exit.
- **In-window posts:** the number of different messages posted during the
  counted search period. That period starts with the timed search and ends
  when stopping is requested or the 30-minute limit is reached, whichever
  happens first. Later cleanup posts are excluded.
- **Posts with observed peer reader:** how many posts appeared in a saved board
  response returned to someone other than their author. Each post counts once,
  even if several teammates received it. Self-reads do not count. This confirms
  that the content was returned, not that it was understood or used. **A zero
  means we found no saved evidence of peer receipt; it does not prove nobody
  saw the posts.** Scripts sometimes read without saving the board response.
- **Distinct post/peer deliveries:** count each different combination of a post
  and the teammate who received it. One post returned to three teammates counts
  as one post in the previous column and three deliveries here. Returning that
  same post to the same teammate again does not add another delivery. This is
  not the number of read requests or repeated reads.
- **Largest author's post share:** the percentage of counted posts written by
  the most frequent poster. For example, 60% means one agent wrote three of
  five posts. It measures posting volume, not whose ideas were most useful.
- **Normalized posting HHI:** a number describing how evenly posting was
  divided across the team. `0` means everyone posted equally; `1` means one
  agent wrote every post. Values near zero mean a more even split. Agents who
  posted nothing are included. It is not a collaboration-quality score.

**First-row example:** on `maze-t03`, the cooperative two-agent team posted five
messages and did not find the exit. Three messages appeared in saved responses
to the other agent, giving three distinct post/peer deliveries. **At least three
of five messages reached a teammate; whether the other two were seen is unknown.**
One agent wrote three posts and the other wrote two, so the largest share is 60%
and the posting concentration is 0.040, close to an even split.

### Exploration-overlap table

- **Condition:** whether agents searched independently or cooperatively, and
  the team size. `independent 4` means four agents searching without a board;
  `cooperative 4` means four agents with a board and coordination instructions.
  Each row combines all six mazes for that setup.
- **Excess cross-agent room entries:** the extra counts caused by different
  agents visiting the same room. A room visited by two agents contributes one
  extra count; a room visited by three contributes two. Repeated visits by the
  same agent do not add extra counts here.
- **Sum of agent-unique rooms:** count the different rooms each agent visited,
  then add those counts. A room visited by two agents counts once for each of
  them. The starting room is excluded.
- **Overlap:** the extra counts in the second column divided by the total in
  the third, shown as a percentage. A higher percentage means more overlap
  between agents' explored rooms. Shared corridors can make some overlap
  necessary, so this is not a direct measure of wasted moves.

For example, if A visits 10 different rooms and B visits the same 10, their
separate counts add to 20. The team visited only 10 different rooms, leaving
10 extra counts. Overlap is therefore `10 / 20 = 50%`. This counts shared rooms,
not repeated moves or work proven avoidable.
