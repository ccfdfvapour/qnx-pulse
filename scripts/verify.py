#!/usr/bin/env python3
"""Run repository acceptance checks. Use the project's virtualenv Python."""
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def run(args, cwd=root, expected=0):
    print('+ ' + ' '.join(map(str, args)), flush=True)
    result = subprocess.run(list(map(str, args)), cwd=cwd, check=False)
    if result.returncode != expected:
        raise SystemExit(f'Expected exit {expected}, got {result.returncode}')


def main():
    out = root / 'artifacts' / 'verification'
    out.mkdir(parents=True, exist_ok=True)
    run([sys.executable, '-m', 'pytest', '-q', '-W', 'error'])
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        raise SystemExit('Node.js/npm is required for frontend acceptance')
    run([npm, 'run', 'build'], root / 'frontend')
    for fixed in (False, True):
        name = 'fixed' if fixed else 'broken'
        trace = out / f'{name}.json'
        run([sys.executable, '-m', 'qnx_pulse', 'demo', '-o', trace] + (['--fixed'] if fixed else []))
        run([sys.executable, '-m', 'qnx_pulse', 'check', trace, '--require-job-markers',
             '--build', root / 'analyzer' / 'qnx_pulse' / 'data' / f'{name}.build',
             '--manifest', root / 'analyzer' / 'qnx_pulse' / 'data' / 'dependencies.json',
             '-o', out / f'{name}-check.json'], expected=0 if fixed else 1)
    print(f'PASS: pytest, frontend build, and red/green CI checks. Reports: {out}')


if __name__ == '__main__':
    main()
