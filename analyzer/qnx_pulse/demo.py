"""Deterministic virtual-time scheduling fixture, never a measured kernel capture.

This module is stdlib-only so emit_trace.py needs no installed dependencies.
"""
import csv
import io
import json


def scenario(fixed: bool = False, cycles: int = 4) -> dict:
    if not 1 <= cycles <= 1000:
        raise ValueError("cycles must be between 1 and 1000")
    events = []

    def add(t, event, tid=1, **kw):
        events.append(dict(ts_us=t, event=event, pid=42, tid=tid, **kw))

    for tid, name, priority, cpu in [(1, "control-loop", 30, 0), (2, "sensor-server", 10, 0),
                                      (3, "storage-worker", 5, 0), (4, "telemetry-compute", 20, 0),
                                      (5, "health-monitor", 8, 1)]:
        add(0, "thread_create", tid, name=name, priority=priority, cpu=cpu)
    for cycle in range(cycles):
        b = cycle * 12000
        m1, m2, job = f"sensor-{cycle}", f"storage-{cycle}", f"control-{cycle}"
        add(b, "running", 2, cpu=0)
        add(b, "running", 5, cpu=1)
        add(b + 200, "msg_send", 2, cpu=0, target_tid=3, resource="storage", message_id=m2)
        add(b + 250, "msg_receive", 3, cpu=0, target_tid=2, message_id=m2)
        add(b + 250, "running", 3, cpu=0)
        add(b + 700, "blocked", 5, cpu=1, state="NANOSLEEP")
        add(b + 800, "ready", 3, cpu=0)
        add(b + 900, "running", 4, cpu=0)
        add(b + 1000, "ready", 4, cpu=0)
        add(b + 1000, "job_release", 1, job_id=job, deadline_us=b + 5000)
        add(b + 1000, "running", 1, cpu=0)
        add(b + 1100, "msg_send", 1, cpu=0, target_tid=2, resource="sensor", message_id=m1)
        if fixed:
            add(b + 1100, "priority", 2, priority=30)
            add(b + 1100, "priority", 3, priority=30)
            add(b + 1200, "running", 3, cpu=0)
            done_storage, done_sensor, complete = 2100, 2700, 3000
            add(b + 1200, "running", 4, cpu=1)
            add(b + 9000, "blocked", 4, cpu=1, state="NANOSLEEP")
        else:
            add(b + 1200, "running", 4, cpu=0)
            add(b + 8000, "blocked", 4, cpu=0, state="NANOSLEEP")
            add(b + 8000, "running", 3, cpu=0)
            done_storage, done_sensor, complete = 9500, 10300, 10600
        add(b + done_storage, "msg_reply", 3, cpu=0, target_tid=2, message_id=m2)
        add(b + done_storage, "blocked", 3, cpu=0, state="RECEIVE")
        add(b + done_storage, "running", 2, cpu=0)
        add(b + done_storage + 10, "msg_receive", 2, cpu=0, target_tid=1, message_id=m1)
        add(b + done_sensor, "msg_reply", 2, cpu=0, target_tid=1, message_id=m1)
        add(b + done_sensor, "blocked", 2, cpu=0, state="RECEIVE")
        add(b + done_sensor, "running", 1, cpu=0)
        add(b + complete, "job_complete", 1, job_id=job)
        add(b + complete, "blocked", 1, cpu=0, state="NANOSLEEP")
        add(b + 11900, "priority", 2, priority=10)
        add(b + 11900, "priority", 3, priority=5)
    return dict(schema_version="qnx-pulse.trace/v1", source="synthetic-fixed" if fixed else "synthetic-inversion",
                cpu_count=2, start_us=0, end_us=cycles * 12000,
                events=sorted(events, key=lambda e: e["ts_us"]), warnings=[])


def render_csv(trace: dict) -> str:
    output = io.StringIO(newline="")
    output.write(f"# qnx-pulse source={trace['source']} cpu_count={trace['cpu_count']} end_us={trace['end_us']}\n")
    fields = ["ts_us", "event", "pid", "tid", "cpu", "priority", "name", "state", "target_pid",
              "target_tid", "resource", "message_id", "job_id", "deadline_us", "release_us", "metadata"]
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for event in trace["events"]:
        writer.writerow({k: json.dumps(v) if k == "metadata" else v for k, v in event.items()})
    return output.getvalue()
