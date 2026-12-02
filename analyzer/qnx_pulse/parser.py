"""Read normalized JSON/JSONL/CSV and QNX traceprinter's default text format.

Binary .kev decoding belongs to the licensed SDP traceprinter utility. Kernel
state-only captures cannot establish lock owners, deadlines or base priorities.
"""
import csv
import io
import json
import re
import subprocess
from pathlib import Path

from pydantic import ValidationError

from .models import Event, Trace

MAX_BYTES = 16 * 1024 * 1024


class TraceError(ValueError):
    pass


def parse_trace(text: str, fmt: str = "auto", cycles_per_sec: float | None = None,
                cpu_count: int | None = None) -> Trace:
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise TraceError("trace exceeds the 16 MiB limit; filter or split the capture")
    text = text.lstrip("\ufeff").strip()
    if not text:
        raise TraceError("trace is empty")
    if "\x00" in text:
        raise TraceError("binary .kev requires qnx-pulse import-kev with QNX traceprinter")
    if fmt == "auto":
        if text.startswith(("{", "[")):
            fmt = "json"
        elif "CPU:" in text and "t:0x" in text:
            fmt = "traceprinter"
        else:
            fmt = "csv"
    try:
        if fmt in ("json", "jsonl"):
            try:
                data = json.loads(text) if fmt == "json" else [json.loads(line) for line in text.splitlines() if line.strip()]
            except json.JSONDecodeError:
                if fmt != "json":
                    raise
                data = [json.loads(line) for line in text.splitlines() if line.strip()]
            if isinstance(data, list):
                data = dict(events=data, source="json-interchange")
            if not isinstance(data, dict):
                raise TraceError("JSON must be an event array or trace object")
        elif fmt == "csv":
            lines = text.splitlines()
            meta = {}
            if lines[0].startswith("# qnx-pulse "):
                meta = dict(re.findall(r"(source|cpu_count|end_us)=([^\s]+)", lines[0]))
            body = "\n".join(line for line in lines if not line.startswith("#"))
            rows = []
            for line, row in enumerate(csv.DictReader(io.StringIO(body)), 2):
                if None in row:
                    raise TraceError(f"CSV line {line}: extra columns")
                clean = {k: v for k, v in row.items() if v not in (None, "")}
                if "metadata" in clean:
                    clean["metadata"] = json.loads(clean["metadata"])
                rows.append(clean)
                if len(rows) > 100_000:
                    raise TraceError("trace exceeds 100000 events")
            data = dict(source="csv-interchange", events=rows) | meta
        elif fmt == "traceprinter":
            data = parse_traceprinter(text, cycles_per_sec)
        else:
            raise TraceError(f"unsupported trace format: {fmt}")
        events = data.get("events", [])
        if not isinstance(events, list) or not all(isinstance(event, dict) for event in events):
            raise TraceError("events must be an array of event objects")
        if len(events) > 100_000:
            raise TraceError("trace exceeds 100000 events")
        inferred = 1 + max((int(e.get("cpu") or 0) for e in events), default=0)
        data.setdefault("cpu_count", inferred)
        if cpu_count is not None:
            data["cpu_count"] = cpu_count
        trace = Trace.model_validate(data)
        if any(a.ts_us > b.ts_us for a, b in zip(trace.events, trace.events[1:])):
            trace.warnings.append("Input events were out of order; stable timestamp sort applied.")
            trace.events.sort(key=lambda e: e.ts_us)
        return trace
    except (ValidationError, json.JSONDecodeError, TypeError, KeyError, ValueError) as exc:
        if isinstance(exc, TraceError):
            raise
        raise TraceError(f"invalid {fmt} trace: {exc}") from exc


HEADER = re.compile(r"^\s*t:0x([0-9a-fA-F]+)\s+CPU:(\d+)\s+(\w+)\s*:\s*(\S+)?(.*)$")
PARAM = re.compile(r"([\w_]+):(?:\"([^\"]*)\"|(\S+))")
STATE = {"THRUNNING": "running", "THREADY": "ready", "THCREATE": "thread_create",
         "THDEAD": "thread_exit", "THDESTROY": "thread_exit"}


def parse_traceprinter(text: str, cycles_per_sec: float | None = None) -> dict:
    if cycles_per_sec is None:
        match = re.search(r"TRACE_CYCLES_PER_SEC\s*::\s*(\d+)", text)
        if match:
            cycles_per_sec = float(match[1])
    if not cycles_per_sec or cycles_per_sec <= 0:
        raise TraceError("traceprinter needs TRACE_CYCLES_PER_SEC or --cycles-per-sec")
    records = []
    for line in text.splitlines():
        match = HEADER.match(line)
        if match:
            raw, cpu, cls, subtype, tail = match.groups()
            records.append([int(raw, 16), int(cpu), cls, subtype or "", tail])
        elif records and line[:1].isspace():
            records[-1][4] += " " + line.strip()
    events, contexts, names = [], {}, {}
    high = 0
    origin = None
    unsupported = 0
    capture_end = 0.0
    for raw, cpu, cls, subtype, tail in records:
        params = {k: a or b for k, a, b in PARAM.findall(tail)}
        if cls == "CONTROL" and subtype == "TIME" and "msb" in params:
            high = int(params["msb"].rstrip(","), 0) << 32
        cycles = raw if raw > 0xFFFFFFFF else high | raw
        if origin is None:
            origin = cycles
        ts = (cycles - origin) * 1_000_000 / cycles_per_sec
        capture_end = max(capture_end, ts)
        if ts < 0:
            raise TraceError("cycle counter moved before origin; retain CONTROL:TIME rollover records")
        # QNX-Pulse TraceEvent strings preserve ownership, job and priority facts.
        if cls in ("USREVENT", "USER") and "QPULSE " in tail:
            payload = tail.split("QPULSE ", 1)[1].strip()
            end = payload.rfind("}")
            data = json.loads(payload[:end + 1])
            # Instrumentation has its own monotonic relative epoch. Kernel time wins
            # so a mixed stream uses one consistent cycle-derived timeline.
            delta = ts - data.get("ts_us", ts)
            for absolute in ("deadline_us", "release_us"):
                if data.get(absolute) is not None:
                    data[absolute] += delta
            data["ts_us"] = ts
            data["cpu"] = cpu
            events.append(data)
            continue
        def number(key, default=0):
            value = params.get(key)
            if value is None:
                return default
            value = value.rstrip(",")
            return int(value, 16 if value.lower().startswith("0x") else 10)
        if cls == "PROCESS" and subtype == "PROCCREATE_NAME":
            names[number("pid")] = params.get("name", "process")
        elif cls == "THREAD" and subtype.startswith("TH"):
            pid, tid = number("pid"), number("tid")
            kind = STATE.get(subtype, "blocked")
            data = dict(ts_us=ts, event=kind, pid=pid, tid=tid, cpu=cpu)
            if kind == "thread_create":
                data["name"] = names.get(pid, f"pid-{pid}")
            if "priority" in params:
                data["priority"] = number("priority")
            if kind == "blocked":
                data["state"] = subtype.removeprefix("TH")
            if kind == "running":
                contexts[cpu] = (pid, tid)
            events.append(data)
        elif cls == "KER_CALL" and subtype.startswith("MSG_SEND"):
            if cpu in contexts:
                pid, tid = contexts[cpu]
                events.append(dict(ts_us=ts, event="msg_send", pid=pid, tid=tid, cpu=cpu,
                                   resource=f"coid:{params.get('coid', '?')}", metadata={"unresolved_peer": True}))
        else:
            unsupported += 1
    if not events:
        raise TraceError("no supported kernel or QPULSE events found")
    cpus = re.search(r"TRACE_CPU_NUM\s*::\s*(\d+)", text)
    return dict(source="qnx-traceprinter", cpu_count=int(cpus[1]) if cpus else max(e["cpu"] for e in events) + 1,
                end_us=capture_end,
                events=events, warnings=[
                    "Kernel-only traces may omit priorities, IPC peers, mutex ownership and job deadlines. Unknown facts are not inferred.",
                    f"Skipped {unsupported} unsupported records; use QPULSE user events to enrich diagnostics."])


def read_trace(path: str | Path, **kwargs) -> Trace:
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise TraceError("trace exceeds the 16 MiB limit")
    try:
        return parse_trace(path.read_text(encoding="utf-8-sig"), **kwargs)
    except UnicodeDecodeError as exc:
        raise TraceError("binary .kev requires qnx-pulse import-kev with QNX traceprinter") from exc


def decode_kev(path: Path, traceprinter: str = "traceprinter") -> str:
    try:
        result = subprocess.run([traceprinter, "-f", str(path)], capture_output=True, timeout=60, check=False)
    except FileNotFoundError as exc:
        raise TraceError("QNX SDP traceprinter not found; install/source SDP or pass --traceprinter") from exc
    except subprocess.TimeoutExpired as exc:
        raise TraceError("traceprinter exceeded 60 seconds") from exc
    if result.returncode:
        raise TraceError("traceprinter failed; check the SDP license and capture validity")
    return result.stdout.decode("utf-8", errors="replace")
