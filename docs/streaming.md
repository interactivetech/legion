# Live Pi output

```sh
legion status SWARM --stream --lines 8
legion status SWARM --stream --agent NAME
legion status NAME --stream --json --no-reasoning
```

On an interactive terminal, streaming shows a rolling window of the latest
12 actions. Adjacent text/reasoning fragments update one row, long content shows
a short tail, and older rows are discarded. The screen refreshes in place without
adding all deltas to terminal history. Use `--lines 8` for a smaller window or
`--scroll` for the original full output. JSON and redirected/piped output remain
append-only. The previous terminal screen and cursor return when the viewer exits.

Press **q** to close the rolling viewer while agents keep running. The terminal
input settings are restored on exit. In a standalone `legion status --stream`
viewer, Ctrl-C also detaches. In the maze driver, Ctrl-C stops the entire smoke;
the embedded view labels this explicitly. Use q there to hide only the view.

`--type`, `--state` and `--parent` select agents at attachment time.
`--stream` cannot be combined with `--events`. Reasoning is included when Pi
emits it; `--no-reasoning` hides it in both text and JSON views. Text output
labels agents and event kinds and strips terminal controls. Waiting notices mean
only that no new live output arrived.

Pi on Docker and Podman is supported. Other harnesses/backends receive an explicit
error. Already-running workers need the instrumented code; viewing does not
restart existing Trials or recover deltas discarded by older launchers.

Live output is transient. It does not enter durable events, sessions, checkpoints,
token accounting or cost calculations. Completed messages still use those durable
paths, so the live viewer does not print them a second time. Each adapter retains
up to 4 MiB/60 s without viewers. Pi's temporary spool is capped at 4 MiB/2048
records, outside workdirs and sessions, and cleaned after calls. Mounted and
remote readers fetch only unseen bounded record files. The controller retains up
to 8 MiB/60 s per subscribed swarm. Gaps explicitly mark missing output; a new
epoch marks a controller reset, and source changes mark worker replacement.

Operator authentication is required for all live routes. Scoped agent tokens
are refused. Create a viewer with `POST /swarms/{swarm}/live/subscriptions`, using
`{"agents": ["NAME"]}` or `{}` as the JSON body. Poll
`GET /swarms/{swarm}/live/subscriptions/{id}?after=0&epoch=E&wait=15` and detach
with `DELETE` at that path. Polling renews the 30-second lease; up to 128 viewers
may attach. Worker routes are `GET /workers/{id}/live/subscriptions` and
`POST /workers/{id}/live/output`, both requiring the current incarnation. A
worker can publish only for agents it owns. Publication stops after leases expire.

Pages contain `epoch`, `next`, `gap`, `reset`, and `records`. Each record includes
controller sequence/time, source epoch/sequence/time, worker/incarnation, agent,
Trial, turn, kind and payload. Independent cursors support multiple viewers;
retried worker batches are deduplicated. Slow viewers and delivery failures do
not block inference. Reconnection can recover only retained data.
