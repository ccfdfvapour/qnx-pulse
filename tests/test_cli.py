import json
import subprocess
import sys
from pathlib import Path

import pytest

from qnx_pulse.cli import main


def test_demo_analysis_and_ci_budgets(tmp_path, capsys):
    trace = tmp_path / 'trace.json'
    report = tmp_path / 'report.json'
    assert main(['demo', '-o', str(trace)]) == 0
    assert main(['analyze', str(trace), '-o', str(report)]) == 0
    assert json.loads(report.read_text())['metrics']['inversion_count'] == 4
    assert main(['check', str(trace), '-o', str(report)]) == 1
    assert not json.loads(report.read_text())['check']['passed']
    assert main(['demo', '--fixed', '-o', str(trace)]) == 0
    assert main(['check', str(trace), '--require-job-markers', '--fail-on', 'warning', '--max-ipc-us', '2000', '--max-p99-jitter-us', '0', '--max-cpu-imbalance', '.5', '-o', str(report)]) == 0
    assert json.loads(report.read_text())['check']['passed']
    assert main(['check', str(trace), '--max-ipc-us', '100', '-o', str(report)]) == 1
    assert main(['check', str(trace), '--max-cpu-imbalance', '.1', '-o', str(report)]) == 1


@pytest.mark.parametrize('args', [['--max-ipc-us', '-1'], ['--max-p99-jitter-us', 'nan'], ['--max-cpu-imbalance', '2']])
def test_invalid_budgets(tmp_path, capsys, args):
    trace = tmp_path / 'trace.json'
    main(['demo', '-o', str(trace)])
    assert main(['check', str(trace)] + args) == 2
    assert 'qnx-pulse:' in capsys.readouterr().err


def test_missing_coverage_cannot_pass_requested_budget(tmp_path, capsys):
    trace = tmp_path / 'trace.json'
    trace.write_text('[{"ts_us":0,"event":"marker"}]')
    assert main(['check', str(trace), '--require-job-markers', '--max-p99-jitter-us', '100']) == 1
    result = json.loads(capsys.readouterr().out)
    assert len(result['check']['failures']) == 2


def test_deadline_budget_controls_deadline_findings(tmp_path, capsys):
    trace = tmp_path / 'trace.json'
    trace.write_text(json.dumps([dict(ts_us=0, event='job_release', deadline_us=10), dict(ts_us=20, event='job_complete')]))
    assert main(['check', str(trace), '--max-deadline-misses', '1']) == 0
    assert main(['check', str(trace)]) == 1


def test_boot_check_and_recommendations(tmp_path, boot_data, capsys):
    broken, fixed, manifest = boot_data
    build = tmp_path / 'sample.build'
    deps = tmp_path / 'deps.json'
    deps.write_text(json.dumps(manifest))
    build.write_text(broken)
    assert main(['boot', str(build), '--manifest', str(deps), '--check']) == 1
    build.write_text(fixed)
    assert main(['boot', str(build), '--manifest', str(deps), '--check']) == 0
    trace = tmp_path / 'trace.json'
    report = tmp_path / 'report.json'
    main(['demo', '-o', str(trace)])
    main(['analyze', str(trace), '--build', str(build), '--manifest', str(deps), '-o', str(report)])
    capsys.readouterr()
    assert main(['recommend', str(report)]) == 0
    assert json.loads(capsys.readouterr().out)['mode'] == 'deterministic'


def test_missing_byok_key_and_file(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('QNX_PULSE_API_KEY', raising=False)
    trace = tmp_path / 't.json'
    report = tmp_path / 'r.json'
    main(['demo', '-o', str(trace)])
    main(['analyze', str(trace), '-o', str(report)])
    assert main(['recommend', str(report), '--byok']) == 2
    assert 'QNX_PULSE_API_KEY' in capsys.readouterr().err
    assert main(['analyze', str(tmp_path / 'missing')]) == 2


def test_csv_output_and_standalone_fallback(tmp_path):
    path = tmp_path / 'trace.csv'
    assert main(['demo', '--csv', '--fixed', '--cycles', '2', '-o', str(path)]) == 0
    assert main(['check', str(path)]) == 0
    root = Path(__file__).resolve().parents[1]
    process = subprocess.run([sys.executable, str(root / 'qnx-target' / 'emit_trace.py'), '--scenario', 'fixed', '--output', str(tmp_path / 'fallback.json')], capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    assert main(['check', str(tmp_path / 'fallback.json')]) == 0


def test_module_entrypoint_and_invalid_input(tmp_path):
    result = subprocess.run([sys.executable, '-m', 'qnx_pulse', '--version'], capture_output=True, text=True)
    assert result.returncode == 0 and '1.0.0' in result.stdout
    assert main(['demo', '--cycles', '0']) == 2
