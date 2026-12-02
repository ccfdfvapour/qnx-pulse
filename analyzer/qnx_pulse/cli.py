"""qnx-pulse CLI: machine-readable reports and predictable CI status codes."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from .boot import BuildError, inspect_build
from .demo import render_csv, scenario
from .engine import analyze
from .models import AnalysisOptions, Report
from .parser import TraceError, decode_kev, parse_trace, read_trace
from .recommend import deterministic, recommend


def emit(data, output=None):
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def load_manifest(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else None


def build_parser():
    parser = argparse.ArgumentParser(prog="qnx-pulse", description="Real-time scheduling and IFS diagnostics for QNX 8.0")
    parser.add_argument("--version", action="version", version="QNX-Pulse 1.0.0")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("analyze", "check"):
        cmd = sub.add_parser(command)
        cmd.add_argument("trace", type=Path)
        cmd.add_argument("--format", default="auto", choices=["auto", "json", "jsonl", "csv", "traceprinter"])
        cmd.add_argument("--cycles-per-sec", type=float)
        cmd.add_argument("--cpu-count", type=int)
        cmd.add_argument("--build", type=Path)
        cmd.add_argument("--manifest", type=Path)
        cmd.add_argument("--output", "-o", type=Path)
        cmd.add_argument("--ipc-threshold-us", type=float, default=2000)
        cmd.add_argument("--imbalance-threshold", type=float, default=.5)
        if command == "check":
            cmd.add_argument("--fail-on", choices=["error", "warning"], default="error")
            cmd.add_argument("--max-deadline-misses", type=int, default=0)
            cmd.add_argument("--max-p99-jitter-us", type=float)
            cmd.add_argument("--max-ipc-us", type=float)
            cmd.add_argument("--max-cpu-imbalance", type=float)
            cmd.add_argument("--require-job-markers", action="store_true")
    cmd = sub.add_parser("boot", help="Inspect .build without executing it")
    cmd.add_argument("build", type=Path)
    cmd.add_argument("--manifest", type=Path)
    cmd.add_argument("--output", "-o", type=Path)
    cmd.add_argument("--check", action="store_true")
    cmd = sub.add_parser("demo", help="Emit a labelled virtual-time fixture")
    cmd.add_argument("--fixed", action="store_true")
    cmd.add_argument("--cycles", type=int, default=4)
    cmd.add_argument("--csv", action="store_true")
    cmd.add_argument("--output", "-o", type=Path)
    cmd = sub.add_parser("import-kev", help="Decode binary .kev with licensed QNX SDP traceprinter")
    cmd.add_argument("capture", type=Path)
    cmd.add_argument("--traceprinter", default="traceprinter")
    cmd.add_argument("--cycles-per-sec", type=float)
    cmd.add_argument("--output", "-o", type=Path)
    cmd = sub.add_parser("recommend", help="Offline fixes or opt-in BYOK via environment variable")
    cmd.add_argument("report", type=Path)
    cmd.add_argument("--byok", action="store_true", help="Use QNX_PULSE_API_KEY; never pass a key as a CLI argument")
    cmd.add_argument("--base-url", default="https://api.openai.com/v1")
    cmd.add_argument("--model", default="gpt-4.1-mini")
    cmd.add_argument("--output", "-o", type=Path)
    cmd = sub.add_parser("serve", help="Serve API, and a built UI if --frontend is supplied")
    cmd.add_argument("--host", default="127.0.0.1")
    cmd.add_argument("--port", type=int, default=8765)
    cmd.add_argument("--frontend", type=Path)
    return parser


def check_report(report, args):
    failures = []
    failing = {"error", "warning"} if args.fail_on == "warning" else {"error"}
    for f in report.findings:
        # The miss budget controls deadline findings independently of --fail-on.
        if f.severity in failing and f.kind != "deadline_miss":
            failures.append(f"{f.id}: {f.title}")
    metrics = report.metrics
    if metrics["deadline_misses"] > args.max_deadline_misses:
        failures.append(f"deadline misses {metrics['deadline_misses']} > budget {args.max_deadline_misses}")
    for key, limit, value in [("p99 jitter", args.max_p99_jitter_us, metrics["jitter"]["p99_us"]),
                              ("IPC latency", args.max_ipc_us, metrics["max_ipc_us"]),
                              ("CPU imbalance", args.max_cpu_imbalance, metrics["cpu_imbalance"] if metrics["cpu_state_coverage"] else None)]:
        if limit is not None and (value is None or value > limit):
            failures.append(f"{key}: {'unavailable' if value is None else value}, limit {limit}")
    if args.require_job_markers and metrics["completed_jobs"] == 0:
        failures.append("no completed jobs; deadline/jitter coverage unavailable")
    return dict(passed=not failures, failures=failures)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command in ("analyze", "check"):
            if args.command == "check":
                limits = [args.max_deadline_misses, args.max_p99_jitter_us, args.max_ipc_us, args.max_cpu_imbalance]
                if any(v is not None and (v < 0 or not __import__('math').isfinite(v)) for v in limits):
                    raise ValueError("CI budgets must be finite and nonnegative")
                if args.max_cpu_imbalance is not None and args.max_cpu_imbalance > 1:
                    raise ValueError("CPU imbalance budget must be between 0 and 1")
            trace = read_trace(args.trace, fmt=args.format, cycles_per_sec=args.cycles_per_sec, cpu_count=args.cpu_count)
            boot = inspect_build(args.build.read_text(encoding="utf-8"), load_manifest(args.manifest)) if args.build else None
            report = analyze(trace, AnalysisOptions(ipc_threshold_us=args.ipc_threshold_us, imbalance_threshold=args.imbalance_threshold), boot)
            data = report.model_dump()
            data["recommendations"] = deterministic(report)
            if args.command == "check":
                data["check"] = check_report(report, args)
                emit(data, args.output)
                return 0 if data["check"]["passed"] else 1
            emit(data, args.output)
        elif args.command == "boot":
            result = inspect_build(args.build.read_text(encoding="utf-8"), load_manifest(args.manifest))
            emit(result, args.output)
            return int(args.check and any(f["severity"] == "error" for f in result["findings"]))
        elif args.command == "demo":
            trace = scenario(args.fixed, args.cycles)
            if args.csv:
                value = render_csv(trace)
                if args.output:
                    args.output.write_text(value, encoding="utf-8")
                else:
                    print(value, end="")
            else:
                emit(trace, args.output)
        elif args.command == "import-kev":
            trace = parse_trace(decode_kev(args.capture, args.traceprinter), "traceprinter", args.cycles_per_sec)
            emit(trace.model_dump(), args.output)
        elif args.command == "recommend":
            import os
            report = Report.model_validate_json(args.report.read_text(encoding="utf-8"))
            key = os.environ.get("QNX_PULSE_API_KEY") if args.byok else None
            if args.byok and not key:
                raise ValueError("--byok requires QNX_PULSE_API_KEY")
            emit(asyncio.run(recommend(report, key, args.base_url, args.model)), args.output)
        elif args.command == "serve":
            import uvicorn
            from .api import create_app
            uvicorn.run(create_app(args.frontend), host=args.host, port=args.port)
        return 0
    except (OSError, ValueError, TraceError, BuildError) as exc:
        print(f"qnx-pulse: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
