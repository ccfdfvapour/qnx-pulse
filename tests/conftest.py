import json
from importlib.resources import files

import pytest

from qnx_pulse.demo import scenario
from qnx_pulse.parser import parse_trace


@pytest.fixture
def broken():
    return parse_trace(json.dumps(scenario()))


@pytest.fixture
def fixed():
    return parse_trace(json.dumps(scenario(True)))


@pytest.fixture
def boot_data():
    data = files('qnx_pulse').joinpath('data')
    return (data.joinpath('broken.build').read_text(), data.joinpath('fixed.build').read_text(),
            json.loads(data.joinpath('dependencies.json').read_text()))


def trace_of(events, end=100, cpus=1, **kwargs):
    return parse_trace(json.dumps(dict(events=events, end_us=end, cpu_count=cpus, **kwargs)))


def ev(t, kind, tid=1, **kwargs):
    return dict(ts_us=t, event=kind, pid=7, tid=tid, **kwargs)
