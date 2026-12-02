# Message-board collaboration audit — s3-maze, 2026-12-02

This report asks whether agents shared information, whether teammates received
it, and whether they used it to search more effectively. The saved logs show
some useful information sharing and some failures after information was received.
Posting many messages does not by itself show that a team collaborated well.

An **agent** is one AI teammate searching its own copy of the maze. A **post** is
one message it puts on the team's shared message board. A **run** is one team's
attempt at one maze. **Cooperative** teams can use the board and are instructed
to coordinate; **independent** teams search without a board.

The key distinction throughout this report is **received versus used**. If the
logs contain a board response with a post in it, we know that the recipient was
shown that post. We do not automatically know that it understood or used it.
If that response is missing from the logs, we do not know whether the post was
seen: a script might have read it without saving the response in the conversation.

This is an observational follow-up to the [study results](../README.md), covering
12 cooperative runs (six two-agent and six four-agent teams, 36 agent slots).
Historical pilot and smoke attempts are excluded. Independent teams provide six
matched mazes at each size for descriptive comparisons. No new experiment or
model request was launched for this audit.

## What the existing evidence can establish

This first table is a guide to what we could measure:

- **Requested measure:** the question we wanted to answer about collaboration.
- **Result or available evidence:** what we found in the saved messages and moves.
- **Limit:** what that evidence does not tell us, or why the result is incomplete.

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

### How to read the run table

**Every row below is cooperative mode.** Independent agents have no message board
and are included only in the later exploration-overlap comparison.

Each row describes one team's attempt at one maze. The columns mean:

- **Maze:** the name of the task, such as `maze-t03`. Matching names mean the
  teams searched the same maze layout.
- **Team:** the collaboration mode and number of agents. `Cooperative 2` means
  two agents that could share messages and were instructed to coordinate.
- **Outcome:** whether the team found the exit. `Exit found` means at least one
  agent reached the verified exit. `No exit found` means the attempt finished
  without finding it. `Search deadline reached` means the search reached its
  time limit without finding the exit.
- **Posts sent:** the number of different messages the team posted during the
  counted search period. That period starts when the search prompt is sent and
  ends when stopping is requested or the 30-minute limit is reached, whichever
  happens first. Later cleanup messages are excluded.
- **Posts returned to a teammate:** how many of those posts we can confirm were
  included in a saved board response to another agent. A post counts once here,
  whether one or several teammates received it. Reading your own post does not
  count. **A zero means no saved evidence of teammate delivery, not proof that
  nobody saw the posts.**
- **Unique post–teammate pairs:** how many different combinations of a post and
  a receiving teammate we can confirm. For example, if agent A's post reaches
  agents B and C, that is one delivered post in the previous column and two
  pairs here: post–B and post–C. If B receives the same post again, the pair
  still counts only once. This column counts neither read requests nor how
  many times someone reread a post.

**First-row example — `maze-t03`, cooperative two-agent team:** the agents sent
five posts. Three of those posts appeared in a board response returned to the
other agent. With only one possible teammate per author, that also gives three
unique post–teammate pairs. **At least three of the five posts reached a teammate;
whether the remaining two were seen is unknown.** A script could have read them
without saving a board response. The team did not find the exit. Delivery alone
does not tell us whether the recipient understood or used a post.

| Maze | Team | Outcome | Posts sent | Posts returned to a teammate | Unique post–teammate pairs |
|---|---|---|---:|---:|---:|
| maze-t03 | Cooperative 2 | No exit found | 5 | 3 | 3 |
| maze-t03 | Cooperative 4 | No exit found | 11 | 9 | 20 |
| maze-t04 | Cooperative 2 | Exit found | 3 | 0 | 0 |
| maze-t04 | Cooperative 4 | No exit found | 9 | 7 | 17 |
| maze-t05 | Cooperative 2 | Search deadline reached | 36 | 27 | 27 |
| maze-t05 | Cooperative 4 | Exit found | 4 | 4 | 5 |
| maze-t06 | Cooperative 2 | Exit found | 1 | 0 | 0 |
| maze-t06 | Cooperative 4 | Exit found | 10 | 8 | 8 |
| maze-t21 | Cooperative 2 | Exit found | 1 | 1 | 1 |
| maze-t21 | Cooperative 4 | Exit found | 11 | 0 | 0 |
| maze-t31 | Cooperative 2 | No exit found | 36 | 15 | 15 |
| maze-t31 | Cooperative 4 | Exit found | 5 | 1 | 1 |

### Who wrote the posts?

These measures describe who wrote the messages. They do not establish whose
ideas were most useful or who led the team. The columns mean:

- **Maze:** the task name, with the same meaning as in the previous table.
- **Team:** the collaboration mode and number of agents, with the same meaning
  as in the previous table.
- **Busiest author's share of posts:** the percentage of the team's counted
  posts written by its most frequent poster. For example, 60% means one agent
  wrote three out of five posts. A high share means one agent did most of the
  posting; it does not mean that agent supplied most of the useful information.
- **Posting concentration (0–1):** a summary of how evenly the whole team
  divided the posting. A value of 0 means every agent posted the same amount;
  1 means a single agent wrote all posts. Values near 0 indicate a more even
  split. Agents that wrote nothing are included in this calculation. This is
  a posting measure, not a collaboration-quality score.

**First-row example:** one agent wrote three of the five posts (60%); the other
wrote two (40%). That is close to an even split, giving a concentration of 0.040.
Concentration ranges from **0 = equal posting shares** to **1 = one agent wrote
all posts**. It is a different measure from how many posts reached a teammate.

| Maze | Team | Busiest author's share of posts | Posting concentration (0–1) |
|---|---|---:|---:|
| maze-t03 | Cooperative 2 | 60.0% | 0.040 |
| maze-t03 | Cooperative 4 | 27.3% | 0.008 |
| maze-t04 | Cooperative 2 | 66.7% | 0.111 |
| maze-t04 | Cooperative 4 | 33.3% | 0.012 |
| maze-t05 | Cooperative 2 | 72.2% | 0.198 |
| maze-t05 | Cooperative 4 | 25.0% | 0.000 |
| maze-t06 | Cooperative 2 | 100.0% | 1.000 |
| maze-t06 | Cooperative 4 | 70.0% | 0.360 |
| maze-t21 | Cooperative 2 | 100.0% | 1.000 |
| maze-t21 | Cooperative 4 | 54.5% | 0.251 |
| maze-t31 | Cooperative 2 | 91.7% | 0.694 |
| maze-t31 | Cooperative 4 | 60.0% | 0.253 |

For the exact calculation, posting concentration is normalized HHI:
`(sum(author_share²) − 1/N) / (1 − 1/N)`. Here `N` is the team size, and an
`author_share` is that agent's fraction of posts: three out of five is 0.6.
The JSON also records how many post–teammate pairs came from each author. That
shows whose messages we can confirm were delivered, not whose advice was used.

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

The columns below mean:

- **Condition:** whether agents searched independently or cooperatively, and
  the team size. `independent 4` means four agents searching without a board.
  Each row combines all six mazes for that setup.
- **Excess cross-agent room entries:** the extra counts caused by different
  agents visiting the same room. A room visited by two agents contributes one
  extra count; a room visited by three agents contributes two. One agent's
  repeat visits to a room do not add extra counts here.
- **Sum of agent-unique rooms:** count the different rooms each agent visited,
  then add those counts together. A room visited by two agents counts once for
  each of them. The starting room is excluded.
- **Overlap:** the extra counts in the second column divided by the total in
  the third, expressed as a percentage. A higher percentage means more overlap
  between agents' explored rooms. Some overlap is necessary to travel through
  shared corridors; it is not automatically wasted work.

**Example:** if A visits 10 different rooms and B visits the same 10, their
separate room counts add to 20. The team visited only 10 different rooms, so
there are 10 extra counts and overlap is `10 / 20 = 50%`. This does not mean
half their moves were wasted: moves and unique-room counts are different.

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
