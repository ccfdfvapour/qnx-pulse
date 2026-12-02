#!/usr/bin/env python3
"""Verify a built C target, including exact C/Python interchange parity.

python scripts/verify_target.py --command ./qnx-target/qnx-pulse-target
Windows/WSL: --command wsl -d DISTRO --exec /mnt/f/.../qnx-pulse-target
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analyzer'))
from qnx_pulse.demo import scenario
from qnx_pulse.engine import analyze
from qnx_pulse.parser import parse_trace


def main():
    if len(sys.argv) < 3 or sys.argv[1] != '--command':
        raise SystemExit(__doc__)
    command = sys.argv[2:]
    for fixed in (False, True):
        for cycles in (1, 4):
            expected = parse_trace(json.dumps(scenario(fixed, cycles)))
            for fmt in ('json', 'csv'):
                args = ['--scenario', 'fixed' if fixed else 'inversion', '--format', fmt, '--cycles', str(cycles)]
                process = subprocess.run(command + args, capture_output=True, text=True, timeout=20)
                assert process.returncode == 0, process.stderr
                actual = parse_trace(process.stdout)
                assert actual.model_dump() == expected.model_dump(), (fixed, cycles, fmt)
                report = analyze(actual)
                assert report.metrics['deadline_misses'] == (0 if fixed else cycles)
    for invalid in (['--cycles', '0'], ['--scenario', 'oops'], ['--format', 'kev'], ['--output']):
        process = subprocess.run(command + invalid, capture_output=True, text=True, timeout=10)
        assert process.returncode == 2, invalid
    for mode in ('inversion', 'fixed'):
        process = subprocess.run(command + ['--live', '--scenario', mode], capture_output=True, text=True, timeout=10)
        assert process.returncode == 0, process.stderr
        trace = parse_trace(process.stdout)
        assert trace.source == 'measured-thread-instrumentation'
        assert len({e.thread for e in trace.events}) == 4
        report = analyze(trace)
        assert report.metrics['completed_jobs'] == 1
        assert len(report.ipc) == 1 and not report.ipc[0]['incomplete']
        assert trace.warnings, 'userspace instrumentation must disclose its limits'
    print('PASS: 8 exact C/Python trace comparisons, 4 invalid inputs, 2 measured thread/IPC runs')


if __name__ == '__main__':
    main()
