# Trace and analysis contract

## Interchange v1

JSON contains a trace envelope and events. All times are **microseconds** on a shared monotonic, relative timeline. PID/TID together identify a thread. Larger QNX numeric priority means greater urgency. CPU indices start at zero.

```json
{
  "schema_version": "qnx-pulse.trace/v1",
  "source": "synthetic-inversion",
  "cpu_count": 2,
  "start_us": 0,
  "end_us": 12000,
  "events": [
    {"ts_us": 0, "event": "thread_create", "pid": 42, "tid": 1, "cpu": 0, "name": "control", "priority": 30},
    {"ts_us": 1000, "event": "job_release", "pid": 42, "tid": 1, "job_id": "j0", "deadline_us": 5000},
    {"ts_us": 1100, "event": "msg_send", "pid": 42, "tid": 1, "target_tid": 2, "resource": "sensor", "message_id": "m0"},
    {"ts_us": 3000, "event": "job_complete", "pid": 42, "tid": 1, "job_id": "j0"}
  ],
  "warnings": []
}
```

The example is a schema illustration with an unfinished IPC request, not a full consistent runnable schedule. In a real capture the reply should be included before the job completes; missing transactions remain censored.

`source` is a provenance label, not cryptographic attestation. The built-in sources are `synthetic-inversion`, `synthetic-fixed`, `measured-thread-instrumentation` and `qnx-traceprinter`. An arbitrary imported label does not establish that data was captured from QNX.

### Event fields

| Field | Meaning |
| --- | --- |
| `ts_us`, `event` | Required timestamp and supported kind |
| `pid`, `tid` | Nonnegative process and thread identifiers; default 1 for small fixtures |
| `cpu` | Observed core/last scheduling core; omit if unknown |
| `priority` | Observed effective priority, 0–255; omit if unknown |
| `name` | Display name on a thread creation or marker |
| `state` | Blocked-state reason, e.g. SEND, REPLY, MUTEX, RECEIVE, NANOSLEEP |
| `target_pid`, `target_tid` | Peer/owner; target PID defaults to sender PID when target TID is given |
| `resource` | Channel/lock label, not automatically resolved from a coid |
| `message_id` | Correlates send/receive/reply; use a stable unique value for each concurrent transaction |
| `job_id`, `deadline_us` | Correlates release/completion and gives an **absolute** relative-timeline deadline |
| `release_us` | Optional contextual release time for interchange adapters |
| `metadata` | Extra context as an object; unknown top-level fields are rejected |

Supported kinds: `thread_create`, `running`, `ready`, `blocked`, `unblocked`, `thread_exit`, `priority`, `msg_send`, `msg_receive`, `msg_reply`, `mutex_lock`, `mutex_unlock`, `job_release`, `job_complete`, `marker`.

A `mutex_lock` with no current/explicit owner acquires the named resource. A second lock request on an owned resource blocks on its owner. An explicit `target_tid` provides ownership even if the capture starts after acquisition. `mutex_unlock` releases waiters for that resource only; a subsequent lock event should identify the actual next owner. A `msg_reply` is emitted by the server with the client's target TID. `msg_receive` is emitted by the server with the sender's target TID. A send-to-reply interval is blocking, including SEND and REPLY phases; receiving does not unblock the client.

Equal timestamps retain input order. Out-of-order events are stably sorted and produce a warning. End time defaults to the last event, so an explicit `end_us` is needed to measure trailing states. A thread's first known priority becomes its displayed base priority; a trace beginning after a boost cannot establish the historical base. Inversion comparisons use current effective priorities.

### JSONL and CSV

An event array, JSONL of event objects, or headered CSV is also accepted. Without an envelope, CPU count is inferred from the largest observed CPU and end time from the last event. The demo CSV begins with:

```text
# qnx-pulse source=synthetic-inversion cpu_count=2 end_us=48000
ts_us,event,pid,tid,cpu,priority,name,state,target_pid,target_tid,resource,message_id,job_id,deadline_us,release_us,metadata
```

Empty optional cells mean unknown. `metadata` is a CSV-escaped JSON object. CSV comments begin with `#`. Keep explicit CPU metadata or pass `--cpu-count` to include completely idle/unobserved cores. The emitted fixture epoch is zero; use a JSON envelope for captures with a distinct nonzero `start_us`.

## Native QNX import

The licensed SDP `traceprinter -f capture.kev` utility decodes binary events. `qnx-pulse import-kev` invokes it with an argument list, a 60-second timeout, and no shell. Failure to decode or find a licensed utility is a tool error (exit 2). The web service does not run `traceprinter` or uploaded files.

The adapter consumes default `t:0x... CPU:.. CLASS :SUBTYPE ...` output, multiline process names, `TRACE_CYCLES_PER_SEC`, `TRACE_CPU_NUM`, and explicit `CONTROL:TIME` high counter words. It combines 32-bit low cycles with the recorded high word. Retain rollover control records; silently guessing a wrap could distort unrelated cores. Custom printer templates are unsupported.

Supported native information:

* THREAD lifecycle and RUNNING/READY states, SEND/REPLY and other blocked states.
* PROCESS names used when thread creation follows the process record.
* MSG_SEND* kernel calls, using the most recent per-core running context for caller identity. Connection IDs remain unresolved unless ownership metadata supplies the peer.
* QPULSE JSON user strings emitted by `pulse.c --live --kernel-events`, including QNX's `USREVENT:EVENT:1001 STR:` label. They carry explicit locks, IPC and job markers; cycle-derived timestamps are used to share the kernel epoch. Absolute job deadlines/releases are shifted by the same timestamp offset.

Unsupported event classes are counted in warnings, not converted into invented events. Interrupt time is not separately subtracted from running-thread spans. CPU statistics represent **observed running-state occupancy**, not a hardware performance-counter utilization measurement. Idle threads of QNX process 1 (per-core TIDs 1..CPU count) are excluded. Verify this mapping against your target configuration when importing an unusual procnto setup.

Thread-state SEND/REPLY waits ending at READY/RUNNING are labelled `completion: observed-unblock`; a timeout can also cause that transition. State-only observations start after entry into the blocking state and carry `partial_start: true`. They establish an observed wait duration without proving a successful MsgReply. Missing end transitions remain right-censored.

## Diagnostic definitions

### Priority inversion and cycles

The engine sweeps event intervals and maintains a wait-for graph. For every blocked high-priority thread, it follows IPC/lock ownership to a runnable leaf. An inversion requires all of:

1. A known owner chain and known effective priorities.
2. A READY leaf with lower priority than the waiter.
3. A third thread actually RUNNING on the leaf's recorded core at a priority between the leaf and the waiter.
4. At least `inversion_min_us` contiguous observed interference (default 100 µs).

The report records the chain, interferer, core and interval. It does not call ordinary bounded server service an inversion. A run on another core does not prove interference; the leaf's last CPU is a conservative affinity proxy, not a decoded complete runmask. Ready migrations or missing runmask data can limit certainty. Closed wait cycles are reported separately as cyclic dependencies; no infinite graph walk occurs. A cycle in a truncated trace is an observed cyclic wait, not proof that no external timeout can resolve it.

This implementation considers current effective priorities, not scheduling partitions or all QNX policies. It does not model adaptive partition budgets, interrupts, sporadic replenishment or migration eligibility beyond observed CPU data. Review the evidence and collect a follow-up capture before treating a finding as a production diagnosis.

### IPC bottlenecks

End-to-end latency is send timestamp to reply timestamp. Where available, `received_us - start_us` is the SEND phase and `end_us - received_us` the REPLY phase. Unfinished requests retain the trace-end lower bound and are excluded from **completed-transaction** percentiles. Their lower bounds can still exceed a CI maximum and trigger a bottleneck. The default warning threshold is 2,000 µs.

### Core distribution

Per-core busy time is the sum of observed RUNNING intervals divided by the complete capture window. A new RUNNING thread preempts the previous runner; migration clears the old core, preventing double counting. The imbalance score is the busiest minus idlest utilization fraction (default warning above 0.5). When no running state exists, `cpu_state_coverage` is false: zero observed occupancy must not be interpreted as an idle system, and an explicit CI CPU budget fails as unavailable.

### Jobs, deadlines and jitter

Release and completion correlate by `(PID:TID, job_id)`. Response time is completion minus release. A completed job misses its deadline exactly when `completion > deadline`; an unfinished job is already a miss if the capture has passed its explicit deadline. Unfinished jobs are excluded from response/jitter percentiles. A missing deadline remains unknown. Duplicate unfinished releases and completions without releases are reported as coverage warnings.

Jitter samples are `abs(response - median_response_for_that_thread)`. Quantiles use sorted linear interpolation at rank `(n - 1)q`. Signed lateness is `completion - deadline` (negative means early). Consistent lateness can coexist with zero jitter. No job markers means deadline/jitter coverage is unknown, not proof of zero misses.

## IFS scope

The inspector accepts inline bootstrap/script sections, file mappings, inline file bodies, attributes, persistent command modifiers, quoted arguments/comments, environment paths, background launches, waits and symlinks. It compares explicitly declared resource contracts in script order and recursively checks manifest-declared DT_NEEDED libraries along the declared library search path. Optional files are not treated as guaranteed present.

It does not execute mkifs, inspect arbitrary host paths, infer ELF dependencies from executable names, or follow external includes/scripts. Directory expansion, preprocessor macros, all mkifs attributes, runtime mount effects and BSP behavior are outside its static model. Use explicit target mappings for unambiguous results. Manifest absence produces coverage warnings; missing metadata never produces a guessed libc dependency.

## Report and CI

Reports use `qnx-pulse.report/v1`; findings have stable within-report IDs, severity, timing bounds, affected thread keys, evidence and a deterministic recommendation. `qnx-pulse check` adds `check.passed` and `check.failures`. Timing budgets operate on unrounded underlying intervals except quantile results, which are rounded to 0.001 µs for interchange. IDs are deterministic for identical sorted input and options, but are not persistent database identifiers.

Input bounds: 16 MiB per trace, 100,000 normalized events, CPUs 0..4095, priorities 0..255, 1 MiB build text, 20 MiB API body. Captures near these limits with many distinct thread identities can be expensive because each sweep interval inspects the active state and graph. Filter large production captures with your SDK before import.
