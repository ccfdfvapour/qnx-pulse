import json

from conftest import ev, trace_of
from qnx_pulse.engine import analyze
from qnx_pulse.models import AnalysisOptions
from qnx_pulse.parser import parse_trace


def test_unlock_does_not_release_waiters_for_another_lock():
    events = [ev(0, 'thread_create', 1, priority=30, cpu=0), ev(0, 'thread_create', 2, priority=5, cpu=0),
              ev(0, 'thread_create', 3, priority=20, cpu=0),
              ev(1, 'mutex_lock', 2, resource='A'), ev(2, 'mutex_lock', 2, resource='B'),
              ev(3, 'mutex_lock', 1, resource='B'), ev(4, 'mutex_unlock', 2, resource='A'),
              ev(5, 'running', 3, cpu=0), ev(50, 'mutex_unlock', 2, resource='B')]
    report = analyze(trace_of(events), AnalysisOptions(inversion_min_us=1))
    finding = next(f for f in report.findings if f.kind == 'priority_inversion')
    assert finding.end_us == 50


def test_wrong_message_id_does_not_end_transaction():
    events = [ev(0, 'msg_send', 1, target_tid=2, message_id='new'),
              ev(20, 'msg_reply', 2, target_tid=1, message_id='old'),
              ev(50, 'msg_reply', 2, target_tid=1, message_id='new')]
    assert analyze(trace_of(events)).ipc[0]['latency_us'] == 50


def test_native_state_only_message_wait_ends_at_observed_ready():
    text = '''TRACE_CYCLES_PER_SEC:: 1000000
t:0x0000 CPU:00 THREAD :THRUNNING pid:50 tid:1
t:0x000a CPU:00 THREAD :THSEND pid:50 tid:1
t:0x0014 CPU:00 THREAD :THREPLY pid:50 tid:1
t:0x0032 CPU:00 THREAD :THREADY pid:50 tid:1
t:0x0064 CPU:00 THREAD :THRUNNING pid:50 tid:1
'''
    report = analyze(parse_trace(text))
    assert len(report.ipc) == 1
    assert report.ipc[0]['latency_us'] == 40
    assert report.ipc[0]['completion'] == 'observed-unblock'
    assert not report.ipc[0]['incomplete']
    assert report.ipc[0]['partial_start']


def test_native_send_call_not_censored_after_unblock():
    text = '''TRACE_CYCLES_PER_SEC:: 1000000
t:0x0 CPU:00 THREAD :THRUNNING pid:50 tid:1
t:0x1 CPU:00 KER_CALL :MSG_SENDV/11 coid:0x100
t:0x2 CPU:00 THREAD :THREPLY pid:50 tid:1
t:0xa CPU:00 THREAD :THREADY pid:50 tid:1
t:0x64 CPU:00 THREAD :THRUNNING pid:50 tid:1
'''
    report = analyze(parse_trace(text))
    assert report.ipc[0]['latency_us'] == 9


def test_qpulse_epoch_shift_keeps_relative_deadline():
    event = ev(5000, 'job_release', deadline_us=6000)
    text = 'TRACE_CYCLES_PER_SEC:: 1000000\nt:0x0 CPU:00 CONTROL :TIME msb:0x0\nt:0x64 CPU:00 USER :USREVENT str:QPULSE ' + json.dumps(event)
    parsed = parse_trace(text).events[0]
    assert parsed.ts_us == 100
    assert parsed.deadline_us == 1100


def test_kernel_send_does_not_replace_enriched_ownership():
    events = [ev(0, 'thread_create', 1, priority=30, cpu=0),
              ev(1, 'msg_send', 1, target_tid=2, resource='sensor', message_id='m1'),
              ev(2, 'msg_send', 1, resource='coid:0x01', metadata={'unresolved_peer': True}),
              ev(3, 'msg_receive', 2, target_tid=1, message_id='m1'),
              ev(10, 'msg_reply', 2, target_tid=1, message_id='m1')]
    report = analyze(trace_of(events, source='qnx-traceprinter'))
    assert len(report.ipc) == 1
    assert report.ipc[0]['resource'] == 'sensor'
    assert report.ipc[0]['receiver'] == '7:2'
    assert report.ipc[0]['latency_us'] == 9
    assert not report.ipc[0]['incomplete']
