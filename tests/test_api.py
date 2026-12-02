import json

import httpx
import pytest
from fastapi.testclient import TestClient

from qnx_pulse.api import create_app
from qnx_pulse.demo import scenario


@pytest.fixture
def client():
    return TestClient(create_app())


def test_health_and_demo(client):
    assert client.get('/api/health').json()['target'] == 'QNX 8.0'
    broken = client.get('/api/demo').json()
    assert broken['report']['metrics']['inversion_count'] == 4
    fixed = client.get('/api/demo?mode=fixed').json()
    assert not fixed['report']['findings']
    assert client.get('/api/demo?mode=invalid').status_code == 422


def test_upload_and_boot(client, boot_data):
    broken, fixed, manifest = boot_data
    response = client.post('/api/analyze', json={'trace_text': json.dumps(scenario(True)), 'build_text': fixed, 'manifest': manifest})
    assert response.status_code == 200
    assert not response.json()['findings']
    response = client.post('/api/boot', json={'build_text': broken, 'manifest': manifest})
    assert response.status_code == 200
    assert len(response.json()['findings']) == 4
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('body', [{}, {'trace_text': 'not a trace'}, {'trace_text': '[]'},
                                 {'trace_text': '[]', 'format': 'binary'}, {'trace_text': '[]', 'cpu_count': 0},
                                 {'trace_text': '[]', 'options': {'ipc_threshold_us': -1}}])
def test_invalid_trace_requests(client, body):
    assert client.post('/api/analyze', json=body).status_code == 422


def test_invalid_boot_request(client):
    assert client.post('/api/boot', json={'build_text': '}'}).status_code == 422
    assert client.post('/api/boot', json={'build_text': 'app', 'manifest': {'app': {'needed': 'bad'}}}).status_code == 422


def test_recommendations_without_a_key_never_call_network(client, monkeypatch):
    def fail(*a, **k):
        pytest.fail('offline recommendations attempted a provider call')
    monkeypatch.setattr(httpx.AsyncClient, 'post', fail)
    report = client.get('/api/demo').json()['report']
    result = client.post('/api/recommend', json={'report': report}).json()
    assert result['mode'] == 'deterministic'
    assert len(result['rules']) == 7
    assert result['ai_text'] is None


def test_byok_summary_and_failure_redaction(client, monkeypatch):
    seen = {}
    async def success(self, url, **kwargs):
        seen.update(kwargs)
        seen['url'] = url
        return httpx.Response(200, json={'choices': [{'message': {'content': 'Restore inheritance; remeasure.'}}]}, request=httpx.Request('POST', url))
    monkeypatch.setattr(httpx.AsyncClient, 'post', success)
    report = client.get('/api/demo').json()['report']
    result = client.post('/api/recommend', json={'report': report, 'api_key': 'secret-key', 'base_url': 'https://example.test/v1'}).json()
    assert result['mode'] == 'byok'
    assert seen['url'] == 'https://example.test/v1/chat/completions'
    payload = json.dumps(seen['json'])
    assert 'secret-key' not in payload
    assert 'ts_us' not in payload  # no raw scheduling stream
    assert 'build_text' not in payload
    async def failure(*a, **k):
        raise httpx.ConnectError('sensitive-provider-info secret-key')
    monkeypatch.setattr(httpx.AsyncClient, 'post', failure)
    result = client.post('/api/recommend', json={'report': report, 'api_key': 'secret-key'}).json()
    assert result['mode'] == 'deterministic'
    assert result['warning']
    assert 'secret-key' not in json.dumps(result)


@pytest.mark.parametrize('url', ['http://remote.example/v1', 'https://user:password@example.com/v1', 'https://example.com/v1?key=bad', 'not-a-url'])
def test_invalid_provider_url(client, url):
    report = client.get('/api/demo').json()['report']
    assert client.post('/api/recommend', json={'report': report, 'api_key': 'secret', 'base_url': url}).status_code == 422


def test_invalid_provider_shape_falls_back(client, monkeypatch):
    async def invalid(self, url, **kwargs):
        return httpx.Response(200, json={'choices': []}, request=httpx.Request('POST', url))
    monkeypatch.setattr(httpx.AsyncClient, 'post', invalid)
    report = client.get('/api/demo').json()['report']
    result = client.post('/api/recommend', json={'report': report, 'api_key': 'x', 'base_url': 'http://127.0.0.1:1234/v1'}).json()
    assert result['warning']
    assert result['rules']


def test_local_cors_and_static_ui(client, tmp_path):
    response = client.options('/api/analyze', headers={'Origin': 'http://127.0.0.1:5173', 'Access-Control-Request-Method': 'POST'})
    assert response.headers['access-control-allow-origin'] == 'http://127.0.0.1:5173'
    response = client.get('/api/health', headers={'Origin': 'https://untrusted.example'})
    assert 'access-control-allow-origin' not in response.headers
    (tmp_path / 'index.html').write_text('<h1>Pulse</h1>')
    (tmp_path / 'assets').mkdir()
    (tmp_path / 'assets' / 'app.js').write_text('console.log("ok")')
    static = TestClient(create_app(tmp_path))
    assert static.get('/').text == '<h1>Pulse</h1>'
    assert static.get('/assets/app.js').status_code == 200
    assert static.get('/api/not-a-route').status_code == 404


def test_request_body_limit(client):
    response = client.post('/api/analyze', content=b'x' * (20 * 1024 * 1024 + 1))
    assert response.status_code == 413
