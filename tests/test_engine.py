import pytest

from qnx_pulse.engine import analyze, percentile
from qnx_pulse.models import AnalysisOptions
from conftest import ev, trace_of


def test_three_thread_inversions_and_deadlines(broken):
    report = analyze(broken)
    findings = [f for f in report.findings if f.kind == 'priority_inversion']
    assert len(findings) == 4
    assert findings[0].threads == ['42:1', '42:2', '42:3', '42:4']
    assert (findings[0].start_us, findings[0].end_us) == (1200, 8000)
    assert findings[0].evidence['interference_us'] == 6800
    assert report.metrics['deadline_misses'] == 4
    assert report.metrics['response']['p99_us'] == 9600
    assert report.metrics['lateness']['p50_us'] == 5600
    assert report.metrics['jitter']['p99_us'] == 0  # consistently late != variable
    assert report.metrics['cpu_utilization'] == [.8625, .058333]
    assert len(report.ipc) == 8
    assert all(not t['incomplete'] for t in report.ipc)


def test_fixed_has_no_hazards(fixed):
    report = analyze(fixed)
    assert not report.findings
    assert report.metrics['deadline_misses'] == report.metrics['inversion_count'] == 0
    assert report.metrics['response']['p99_us'] == 2000
    assert report.metrics['max_ipc_us'] == 1900


def mutex_trace(cpu=0, priority=20, boost=False, unknown=False):
    events = [ev(0, 'thread_create', 1, cpu=0, priority=30),
              ev(0, 'thread_create', 2, cpu=0, **({} if unknown else dict(priority=5))),
              ev(0, 'thread_create', 3, cpu=cpu, priority=priority),
              ev(0, 'running', 2, cpu=0), ev(1, 'mutex_lock', 2, resource='lock'),
              ev(2, 'ready', 2), ev(3, 'mutex_lock', 1, resource='lock')]
    if boost:
        events.append(ev(4, 'priority', 2, priority=30))
    events += [ev(5, 'running', 3, cpu=cpu), ev(50, 'blocked', 3), ev(50, 'running', 2),
               ev(60, 'mutex_unlock', 2, resource='lock'), ev(61, 'running', 1, cpu=0)]
    return trace_of(events, cpus=2)


def test_mutex_owner_detection():
    report = analyze(mutex_trace(), AnalysisOptions(inversion_min_us=1))
    findings = [f for f in report.findings if f.kind == 'priority_inversion']
    assert len(findings) == 1
    assert findings[0].threads == ['7:1', '7:2', '7:3']
    assert findings[0].start_us == 5
    assert findings[0].end_us == 50


@pytest.mark.parametrize('kwargs', [dict(cpu=1), dict(priority=3), dict(priority=35), dict(boost=True), dict(unknown=True)])
def test_no_false_inversion(kwargs):
    report = analyze(mutex_trace(**kwargs), AnalysisOptions(inversion_min_us=1))
    assert not any(f.kind == 'priority_inversion' for f in report.findings)


def test_nested_ipc_cycle_terminates():
    trace = trace_of([ev(0, 'msg_send', 1, target_tid=2), ev(1, 'msg_send', 2, target_tid=1)])
    report = analyze(trace)
    assert sum(f.kind == 'ipc_cycle' for f in report.findings) == 1
    assert report.metrics['ipc'][0]['incomplete'] == 2
    assert any('right-censored' in w for w in report.warnings)


def test_unfinished_job_and_unmatched_completion():
    report = analyze(trace_of([ev(0, 'job_release', deadline_us=20), ev(1, 'job_complete', 2)]))
    assert report.metrics['deadline_misses'] == 1
    assert report.metrics['completed_jobs'] == 0
    assert report.metrics['jitter']['p99_us'] is None
    assert report.metrics['jobs'][0]['incomplete']
    assert 'Completion without release' in report.warnings[0]


def test_jitter_quantiles_and_multiple_jobs():
    events = []
    for tid, responses in [(1, [10, 20, 40]), (2, [80, 80, 80])]:
        for i, response in enumerate(responses):
            events += [ev(i * 100, 'job_release', tid, job_id=str(i), deadline_us=i * 100 + 90),
                       ev(i * 100 + response, 'job_complete', tid, job_id=str(i))]
    report = analyze(trace_of(events, end=300))
    assert report.metrics['jitter']['p50_us'] == 0
    assert report.metrics['jitter']['p95_us'] == 17.5
    assert report.metrics['jitter']['p99_us'] == 19.5
    assert report.metrics['deadline_misses'] == 0


def test_running_events_preempt_and_migrate_without_overcount():
    report = analyze(trace_of([ev(0, 'running', 1, cpu=0), ev(10, 'running', 2, cpu=0), ev(20, 'running', 2, cpu=1), ev(30, 'blocked', 2)], cpus=2))
    assert report.metrics['cpu_busy_us'] == [20, 10]
    assert all(0 <= v <= 1 for v in report.metrics['cpu_utilization'])
    assert next(s for s in report.spans if s['thread'] == '7:1' and s['start_us'] == 10)['state'] == 'READY'


def test_native_idle_not_counted():
    report = analyze(trace_of([dict(ts_us=0, event='running', pid=1, tid=1, cpu=0)], source='qnx-traceprinter'))
    assert report.metrics['cpu_utilization'] == [0]


def test_zero_duration_and_no_jobs():
    report = analyze(trace_of([ev(0, 'marker')], end=0))
    assert report.duration_us == 0
    assert report.metrics['cpu_utilization'] == [0]
    assert any('No paired job markers' in w for w in report.warnings)


def test_ipc_phases_and_peer_scoping():
    events = [ev(0, 'msg_send', 1, target_tid=2, message_id='a', resource='x'),
              ev(5, 'msg_receive', 2, target_tid=1, message_id='a'),
              ev(6, 'msg_reply', 3, target_tid=1, message_id='a'),  # unrelated server
              ev(30, 'msg_reply', 2, target_tid=1, message_id='a')]
    report = analyze(trace_of(events))
    assert len(report.ipc) == 1
    assert report.ipc[0]['received_us'] == 5
    assert report.ipc[0]['latency_us'] == 30
    assert not report.ipc[0]['incomplete']


@pytest.mark.parametrize('values,q,expected', [([], .99, None), ([1], .5, 1), ([1, 2, 3, 4], .5, 2.5), ([0, 10], .95, 9.5)])
def test_percentile(values, q, expected):
    assert percentile(values, q) == expected
