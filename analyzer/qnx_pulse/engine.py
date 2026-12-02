"""Evidence-based interval sweep; unknown priority/ownership never proves inversion."""
from collections import defaultdict
from itertools import groupby
from typing import Any

from .models import AnalysisOptions, Finding, Report, Trace


def percentile(values: list[float], q: float) -> float | None:
    """Linear interpolation, identical for CLI and UI (empty is unknown)."""
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * q
    lo = int(index)
    hi = min(lo + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo), 3)


def quantiles(values: list[float]) -> dict:
    return {f"p{int(q * 100)}_us": percentile(values, q) for q in (0.5, 0.95, 0.99)}


def analyze(trace: Trace, options: AnalysisOptions | None = None, boot: dict | None = None) -> Report:
    options = options or AnalysisOptions()
    events = sorted(trace.events, key=lambda e: e.ts_us)
    threads: dict[str, dict[str, Any]] = {}
    runners: dict[int, str] = {}
    edges: dict[str, str] = {}
    locks: dict[str, str] = {}
    waiting_locks: dict[str, str] = {}
    pending: dict[str, dict] = {}
    releases: dict[tuple[str, str], dict] = {}
    jobs, ipc, spans, findings = [], [], [], []
    inversions: dict[tuple, list] = defaultdict(list)
    deadlocks: dict[tuple, list] = defaultdict(list)
    warnings = list(trace.warnings)
    busy = [0.0] * trace.cpu_count

    def thread(key):
        return threads.setdefault(key, dict(id=key, name=f"thread-{key}", priority=None,
                                            base_priority=None, cpu=None, state="UNKNOWN"))

    def state(key, value, cpu=None):
        info = thread(key)
        for core in list(runners):
            if runners[core] == key:
                del runners[core]
        if cpu is not None:
            info["cpu"] = cpu
        info["state"] = value
        if value == "RUNNING" and info["cpu"] is not None:
            core = info["cpu"]
            previous = runners.get(core)
            if previous and previous != key:
                thread(previous)["state"] = "READY"
            runners[core] = key

    def extend(store, signature, start, end):
        parts = store[signature]
        if parts and parts[-1][1] == start:
            parts[-1][1] = end
        else:
            parts.append([start, end])

    last_spans = {}

    def interval(start, end):
        if end <= start:
            return
        for key, info in threads.items():
            if info["state"] == "EXITED":
                continue
            item = dict(thread=key, state=info["state"], cpu=info["cpu"], priority=info["priority"],
                        start_us=start, end_us=end)
            last = last_spans.get(key)
            if last and last["end_us"] == start and all(last[k] == item[k] for k in ("state", "cpu", "priority")):
                last["end_us"] = end
            else:
                spans.append(item)
                last_spans[key] = item
        for cpu, key in runners.items():
            # QNX process 1's per-core idle threads aren't useful work.
            pid, tid = map(int, key.split(":"))
            idle = trace.source == "qnx-traceprinter" and pid == 1 and 1 <= tid <= trace.cpu_count
            if not idle:
                busy[cpu] += end - start
        seen_cycles = set()
        for waiter in edges:
            chain = [waiter]
            while chain[-1] in edges:
                nxt = edges[chain[-1]]
                if nxt in chain:
                    cycle = tuple(sorted(chain[chain.index(nxt):]))
                    if cycle not in seen_cycles:
                        extend(deadlocks, cycle, start, end)
                        seen_cycles.add(cycle)
                    break
                chain.append(nxt)
            else:
                high, owner = thread(waiter), thread(chain[-1])
                hp, lp, cpu = high["priority"], owner["priority"], owner["cpu"]
                if hp is None or lp is None or hp <= lp or owner["state"] != "READY" or cpu is None:
                    continue
                interferer = runners.get(cpu)
                if interferer is None or interferer in chain:
                    continue
                mp = thread(interferer)["priority"]
                if mp is not None and lp < mp < hp:
                    extend(inversions, (tuple(chain), interferer, cpu), start, end)

    previous = trace.start_us
    for timestamp, group in groupby(events, key=lambda e: e.ts_us):
        interval(previous, timestamp)
        for event in group:
            key = event.thread
            info = thread(key)
            if event.name:
                info["name"] = event.name
            if event.priority is not None:
                info["priority"] = event.priority
                if info["base_priority"] is None:
                    info["base_priority"] = event.priority
            if event.cpu is not None:
                info["cpu"] = event.cpu
            kind = event.event
            if kind == "thread_create":
                state(key, "READY", event.cpu)
            elif kind in ("running", "ready", "unblocked", "thread_exit"):
                state(key, {"running": "RUNNING", "ready": "READY", "unblocked": "READY", "thread_exit": "EXITED"}[kind], event.cpu)
                if kind in ("unblocked", "thread_exit"):
                    edges.pop(key, None)
                    waiting_locks.pop(key, None)
                if trace.source == "qnx-traceprinter" and key in pending and pending[key].get("kernel_only"):
                    transaction = pending.pop(key)
                    transaction.update(end_us=timestamp, latency_us=timestamp - transaction["start_us"],
                                       incomplete=False, completion="observed-unblock")
                    ipc.append(transaction)
                    edges.pop(key, None)
            elif kind == "blocked":
                state(key, event.state or "BLOCKED", event.cpu)
                owner = event.target or locks.get(event.resource or "")
                if owner:
                    edges[key] = owner
                    if event.state == "MUTEX" and event.resource:
                        waiting_locks[key] = event.resource
                if trace.source == "qnx-traceprinter" and event.state in ("SEND", "REPLY") and key not in pending:
                    pending[key] = dict(sender=key, receiver=None, resource="kernel-message-wait", message_id=None,
                                        start_us=timestamp, received_us=timestamp if event.state == "REPLY" else None,
                                        kernel_only=True, partial_start=True)
            elif kind == "msg_send":
                if event.metadata.get("unresolved_peer") and key in pending and not pending[key].get("kernel_only"):
                    # The kernel call follows a richer QPULSE pre-call marker.
                    # Keep its ownership, resource and message correlation.
                    continue
                if key in pending:
                    warnings.append(f"Overlapping MsgSend for {key}; previous transaction was incomplete.")
                pending[key] = dict(sender=key, receiver=event.target, resource=event.resource or "unknown-channel",
                                    message_id=event.message_id, start_us=timestamp, received_us=None)
                if event.metadata.get("unresolved_peer"):
                    pending[key]["kernel_only"] = True
                state(key, "SEND", event.cpu)
                if event.target:
                    edges[key] = event.target
                    thread(event.target)
            elif kind == "msg_receive":
                for sender, transaction in pending.items():
                    match = event.message_id is not None and transaction["message_id"] == event.message_id
                    if (match and transaction["receiver"] in (None, key)) or (event.target == sender and transaction["receiver"] in (None, key)):
                        transaction["received_us"] = timestamp
                        transaction["receiver"] = key
                        edges[sender] = key
                        state(sender, "REPLY")
            elif kind == "msg_reply":
                candidates = [sender for sender, p in pending.items()
                              if (event.target == sender or (event.target is None and event.message_id is not None and event.message_id == p["message_id"]))
                              and (event.message_id is None or p["message_id"] == event.message_id)
                              and p["receiver"] in (None, key)]
                for sender in candidates:
                    transaction = pending.pop(sender)
                    transaction.update(end_us=timestamp, latency_us=timestamp - transaction["start_us"], incomplete=False)
                    ipc.append(transaction)
                    edges.pop(sender, None)
                    state(sender, "READY")
            elif kind == "mutex_lock":
                owner = event.target or locks.get(event.resource or "")
                if owner and owner != key:
                    edges[key] = owner
                    state(key, "MUTEX", event.cpu)
                    if event.resource:
                        waiting_locks[key] = event.resource
                elif event.resource:
                    locks[event.resource] = key
            elif kind == "mutex_unlock" and event.resource:
                if locks.get(event.resource) == key:
                    locks.pop(event.resource)
                    for waiter, owner in list(edges.items()):
                        if owner == key and waiting_locks.get(waiter) == event.resource:
                            edges.pop(waiter)
                            waiting_locks.pop(waiter)
                            state(waiter, "READY")
            elif kind == "job_release":
                job_key = (key, event.job_id or "default")
                if job_key in releases:
                    warnings.append(f"Repeated unfinished job {job_key}; use distinct job_id values.")
                releases[job_key] = dict(thread=key, job_id=job_key[1], release_us=timestamp, deadline_us=event.deadline_us)
            elif kind == "job_complete":
                release = releases.pop((key, event.job_id or "default"), None)
                if release:
                    deadline = release["deadline_us"]
                    jobs.append(release | dict(completion_us=timestamp, response_us=timestamp - release["release_us"],
                                                lateness_us=timestamp - deadline if deadline is not None else None, incomplete=False))
                else:
                    warnings.append(f"Completion without release for {key}/{event.job_id or 'default'}.")
        previous = timestamp
    end = trace.end_us if trace.end_us is not None else previous
    interval(previous, end)
    duration = end - trace.start_us
    for transaction in pending.values():
        transaction.update(end_us=end, latency_us=end - transaction["start_us"], incomplete=True)
        ipc.append(transaction)
    for release in releases.values():
        jobs.append(release | dict(completion_us=None, response_us=None,
                                  lateness_us=end - release["deadline_us"] if release["deadline_us"] is not None else None,
                                  incomplete=True))

    def finding(kind, severity, title, detail, recommendation, **kwargs):
        findings.append(Finding(id=f"{kind}-{len(findings) + 1:03d}", kind=kind, severity=severity,
                                title=title, detail=detail, recommendation=recommendation, **kwargs))

    for (chain, interferer, cpu), parts in inversions.items():
        for start, stop in parts:
            if stop - start < options.inversion_min_us:
                continue
            finding("priority_inversion", "error", f"Priority inversion: {len(chain)}-thread dependency chain",
                    f"{' → '.join(chain)} waits while {interferer} runs on CPU {cpu} for {stop - start:g} µs.",
                    "Restore QNX channel priority inheritance (remove _NTO_CHF_FIXED_PRIORITY). For mutexes use PTHREAD_PRIO_INHERIT; propagate urgency through nested servers and bound critical sections.",
                    start_us=start, end_us=stop, threads=list(chain) + [interferer],
                    evidence=dict(chain=list(chain), interferer=interferer, cpu=cpu, interference_us=stop - start))
    for cycle, parts in deadlocks.items():
        for start, stop in parts:
            finding("ipc_cycle", "error", "Cyclic wait dependency", " → ".join(cycle) + " forms a closed wait graph.",
                    "Break synchronous request cycles; impose a server/lock ordering or use pulses for one-way notification.",
                    start_us=start, end_us=stop, threads=list(cycle))
    by_resource = defaultdict(list)
    for transaction in ipc:
        by_resource[transaction["resource"]].append(transaction)
    ipc_metrics = []
    for resource, transactions in sorted(by_resource.items()):
        completed = [t["latency_us"] for t in transactions if not t["incomplete"]]
        ipc_metrics.append(dict(resource=resource, count=len(completed), incomplete=sum(t["incomplete"] for t in transactions),
                                max_us=max(completed, default=None), **quantiles(completed)))
        slow = [t for t in transactions if t["latency_us"] > options.ipc_threshold_us]
        if slow:
            worst = max(slow, key=lambda t: t["latency_us"])
            finding("ipc_bottleneck", "warning", f"IPC bottleneck: {resource}",
                    f"{len(slow)} transactions exceed {options.ipc_threshold_us:g} µs; worst observed wait {worst['latency_us']:g} µs.",
                    "Measure SEND versus REPLY time, shorten server work, avoid nested blocking I/O, and consider a worker pool or bounded asynchronous handoff.",
                    start_us=worst["start_us"], end_us=worst["end_us"],
                    threads=[worst["sender"]] + ([worst["receiver"]] if worst["receiver"] else []), evidence=dict(resource=resource, slow_count=len(slow), worst=worst))
    utilization = [round(value / duration, 6) if duration else 0 for value in busy]
    imbalance = max(utilization) - min(utilization)
    if trace.cpu_count > 1 and imbalance > options.imbalance_threshold:
        finding("cpu_imbalance", "warning", "CPU core load is uneven",
                f"Busiest-minus-idlest utilization is {imbalance * 100:.1f} percentage points.",
                "Review runmasks and move independent work to an idle core; preserve required affinity and confirm with a new trace.",
                evidence=dict(utilization=utilization, imbalance=imbalance))
    missed = [j for j in jobs if j["lateness_us"] is not None and j["lateness_us"] > 0]
    for job in missed:
        finding("deadline_miss", "error", f"Deadline missed: {job['job_id']}",
                f"{job['thread']} is {'still unfinished and at least ' if job['incomplete'] else ''}{job['lateness_us']:g} µs late.",
                "Resolve upstream blocking first, bound execution time, and remeasure before changing the period or deadline.",
                start_us=job["deadline_us"], end_us=job["completion_us"] or end,
                threads=[job["thread"]], evidence=job)
    responses = [j["response_us"] for j in jobs if j["response_us"] is not None]
    lateness = [j["lateness_us"] for j in jobs if not j["incomplete"] and j["lateness_us"] is not None]
    # Jitter = absolute deviation from each thread's median response time.
    per_thread = defaultdict(list)
    for job in jobs:
        if job["response_us"] is not None:
            per_thread[job["thread"]].append(job["response_us"])
    jitter = [abs(r - percentile(rs, .5)) for rs in per_thread.values() for r in rs]
    if not jobs:
        warnings.append("No paired job markers: jitter and deadline coverage are unavailable.")
    if any(t["priority"] is None for t in threads.values()):
        warnings.append("Some effective priorities are unknown; inversion detection is limited to known-priority threads.")
    if not any(e.event == "running" and e.cpu is not None for e in events):
        warnings.append("No CPU running states: core occupancy is unobserved; zero recorded busy time does not establish idle cores.")
    if any(t["incomplete"] for t in ipc):
        warnings.append("Open IPC transactions are right-censored at trace end; their waits are lower bounds.")
    if boot:
        for item in boot["findings"]:
            findings.append(Finding.model_validate(item))
    metrics = dict(cpu_utilization=utilization, cpu_busy_us=busy, cpu_imbalance=round(imbalance, 6),
                   cpu_state_coverage=any(e.event == "running" and e.cpu is not None for e in events),
                   ipc=ipc_metrics, jobs=jobs, job_count=len(jobs), completed_jobs=len(responses),
                   deadline_misses=len(missed), response=quantiles(responses), jitter=quantiles(jitter),
                   lateness=quantiles(lateness), max_ipc_us=max((t["latency_us"] for t in ipc), default=None),
                   inversion_count=sum(f.kind == "priority_inversion" for f in findings))
    return Report(source=trace.source, start_us=trace.start_us, duration_us=duration, events=events, threads=list(threads.values()),
                  spans=sorted(spans, key=lambda s: (s["start_us"], s["thread"])), ipc=ipc,
                  findings=findings, metrics=metrics, boot=boot, warnings=list(dict.fromkeys(warnings)))
