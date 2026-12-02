import json
import subprocess

import pytest

from qnx_pulse.demo import render_csv, scenario
from qnx_pulse.parser import TraceError, decode_kev, parse_trace, read_trace


@pytest.mark.parametrize('fixed', [False, True])
def test_json_csv_roundtrip(fixed):
    raw = scenario(fixed)
    first = parse_trace(json.dumps(raw))
    second = parse_trace(render_csv(raw))
    assert first.model_dump() == second.model_dump()


def test_array_jsonl_and_bom():
    events = scenario()['events']
    lines = '\n'.join(json.dumps(e) for e in events)
    assert len(parse_trace(lines).events) == len(events)
    assert parse_trace('\ufeff' + json.dumps(events)).cpu_count == 2
    assert parse_trace(lines, 'jsonl').events == parse_trace(json.dumps(events)).events


@pytest.mark.parametrize('text', ['', ' ', '{}', '[]', 'null', '{bad', 'ts_us,event\n1,nope', '\x00binary'])
def test_invalid_inputs(text):
    with pytest.raises(TraceError):
        parse_trace(text)


@pytest.mark.parametrize('field,value', [('ts_us', -1), ('ts_us', float('nan')), ('ts_us', float('inf')),
                                        ('priority', 256), ('cpu', -1), ('event', 'not-an-event'), ('typo', 1)])
def test_invalid_fields(field, value):
    event = dict(ts_us=1, event='running') | {field: value}
    with pytest.raises(TraceError):
        parse_trace(json.dumps([event]))


@pytest.mark.parametrize('override', [dict(cpu_count=1), dict(start_us=2), dict(end_us=0), dict(schema_version='v99')])
def test_invalid_bounds(override):
    with pytest.raises(TraceError):
        parse_trace(json.dumps(dict(events=[dict(ts_us=1, event='running', cpu=1)]) | override))


def test_stable_sort_and_cpu_override():
    events = [dict(ts_us=2, event='running'), dict(ts_us=1, event='ready'), dict(ts_us=1, event='priority', priority=20)]
    trace = parse_trace(json.dumps(events), cpu_count=4)
    assert [e.event for e in trace.events] == ['ready', 'priority', 'running']
    assert trace.cpu_count == 4
    assert 'out of order' in trace.warnings[0]


def test_csv_metadata_and_invalid_columns():
    trace = parse_trace('ts_us,event,pid,tid,metadata\n0,marker,1,2,"{""note"":""hello""}"')
    assert trace.events[0].metadata == {'note': 'hello'}
    with pytest.raises(TraceError, match='extra columns'):
        parse_trace('ts_us,event\n1,running,extra')


def test_size_and_format_limits(monkeypatch):
    monkeypatch.setattr('qnx_pulse.parser.MAX_BYTES', 5)
    with pytest.raises(TraceError, match='limit'):
        parse_trace('abcdef')
    monkeypatch.setattr('qnx_pulse.parser.MAX_BYTES', 100)
    with pytest.raises(TraceError, match='unsupported'):
        parse_trace('abc', 'xml')


def test_binary_file(tmp_path):
    path = tmp_path / 'native.kev'
    path.write_bytes(b'\xff\x80\x00\x01')
    with pytest.raises(TraceError, match='binary .kev'):
        read_trace(path)


def test_traceprinter_states_multiline_and_rollover():
    text = '''TRACE_CYCLES_PER_SEC:: 1000000
TRACE_CPU_NUM:: 2
t:0xfffffff0 CPU:00 CONTROL :TIME msb:0x00000001, lsb(offset):0xfffffff0
t:0xfffffff2 CPU:00 PROCESS :PROCCREATE_NAME
    ppid:1
    pid:40
    name:sensor-service
t:0xfffffff3 CPU:00 THREAD :THCREATE pid:40 tid:2 priority:10
t:0xfffffff5 CPU:00 THREAD :THRUNNING pid:40 tid:2
t:0x00000000 CPU:00 CONTROL :TIME msb:0x00000002, lsb(offset):0x00000000
t:0x00000004 CPU:00 KER_CALL :MSG_SENDV/11 coid:0x42
t:0x00000008 CPU:00 THREAD :THREPLY pid:40 tid:2
t:0x0000000a CPU:00 THREAD :THREADY pid:40 tid:2
t:0x00000010 CPU:00 INT_EXIT :0x00000001
'''
    trace = parse_trace(text)
    assert trace.source == 'qnx-traceprinter'
    assert trace.cpu_count == 2
    assert trace.events[0].name == 'sensor-service'
    assert trace.events[2].event == 'msg_send'
    assert trace.events[2].ts_us == 20
    assert trace.events[3].state == 'REPLY'
    assert trace.end_us == 32


def test_traceprinter_requires_clock_and_supported_events():
    text = 't:0x00000010 CPU:00 THREAD :THRUNNING pid:5 tid:1'
    with pytest.raises(TraceError, match='CYCLES_PER_SEC'):
        parse_trace(text)
    assert parse_trace(text, cycles_per_sec=2_000_000).events[0].ts_us == 0
    with pytest.raises(TraceError, match='no supported'):
        parse_trace('t:0x0 CPU:00 INT_EXIT :0x01', cycles_per_sec=1)


@pytest.mark.parametrize('label', ['USER :USREVENT event:1001 str:', 'USREVENT:EVENT:1001 STR:'])
def test_qpulse_user_events_preserve_context(label):
    data = dict(ts_us=99999, event='job_release', pid=50, tid=4, deadline_us=100099)
    text = 'TRACE_CYCLES_PER_SEC:: 1000000\nt:0x0 CPU:00 CONTROL :TIME msb:0x0\nt:0xa CPU:01 ' + label + '"QPULSE ' + json.dumps(data) + '"'
    trace = parse_trace(text)
    assert trace.events[0].ts_us == 10
    assert trace.events[0].cpu == 1
    assert trace.events[0].job_id is None
    assert trace.events[0].deadline_us == 110


def test_decode_kev_success_and_failures(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess([], 0, b'trace', b''))
    assert decode_kev(tmp_path / 'capture.kev') == 'trace'
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess([], 2, b'', b'license data'))
    with pytest.raises(TraceError, match='license'):
        decode_kev(tmp_path / 'capture.kev')
    def missing(*a, **k):
        raise FileNotFoundError()
    monkeypatch.setattr(subprocess, 'run', missing)
    with pytest.raises(TraceError, match='not found'):
        decode_kev(tmp_path / 'capture.kev')
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired('traceprinter', 60)
    monkeypatch.setattr(subprocess, 'run', timeout)
    with pytest.raises(TraceError, match='60 seconds'):
        decode_kev(tmp_path / 'capture.kev')


@pytest.mark.parametrize('events', ['bad', {}, [None], ['running'], [1]])
def test_non_object_event_shapes_are_input_errors(events):
    with pytest.raises(TraceError, match='event objects'):
        parse_trace(json.dumps({'events': events}))
