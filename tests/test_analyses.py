import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.analysis_runner import AnalysisFailure, execute_analysis, fetch_dataset, read_result, validate_result
from backend.app.config import Settings
from backend.app.jobs import AnalysisInput, JobStore
from backend.app.main import create_app
from backend.app.market import MarketError
from backend.app.storage import Store


def test_atomic_claim_cancel_retry_prevents_late_results(tmp_path):
    first, second = Store(tmp_path), Store(tmp_path)
    a, b = JobStore(first), JobStore(second)
    job = a.create(AnalysisInput())
    running, old_token = a.claim(job['id'])
    assert running['attempts'] == 1 and b.claim(job['id']) is None
    assert b.cancel(job['id'])['status'] == 'cancelled'
    assert a.update(job['id'], token=old_token, allowed={'running'}, status='complete') is None
    assert b.retry(job['id'])['status'] == 'queued'
    newer, new_token = b.claim(job['id'])
    assert new_token != old_token and newer['attempts'] == 1
    assert a.update(job['id'], token=old_token, allowed={'running'}, status='complete') is None
    assert b.update(job['id'], token=new_token, allowed={'running'}, status='complete', result={'summary': 'saved'})
    first.close(); second.close()
    persisted = Store(tmp_path)
    assert JobStore(persisted).get(job['id'])['result']['summary'] == 'saved'
    persisted.close()


def test_job_capacity_and_strict_inputs(tmp_path):
    store = Store(tmp_path); jobs = JobStore(store)
    for _ in range(8):
        jobs.create(AnalysisInput())
    with pytest.raises(MarketError, match='Eight'):
        jobs.create(AnalysisInput())
    for kwargs in [{'symbols': ['aapl','AAPL']}, {'investment': float('nan')}, {'horizon': 1000},
                   {'kind': 'python'}, {'kind': 'risk', 'code': 'pass'}, {'shell': 'bad'}]:
        with pytest.raises(ValidationError):
            AnalysisInput(**kwargs)
    store.close()


def test_result_schema_rejects_unsafe_or_invalid_numbers_and_charts():
    valid = {'summary': 'ok', 'rows': [{'x': 1}], 'series': [{'label': 'a', 'points': [{'date': '2026-01-02', 'value': 2}]}]}
    assert validate_result(json.dumps(valid))['rows'][0]['x'] == 1
    for bad in [dict(valid, series=[{'label': 'a', 'points': [{'date': '2026-02-31', 'value': 2}]}]),
                dict(valid, rows=[{'x': float('inf')}]), dict(valid, metrics=[{'label': 'bad', 'value': float('nan')}]),
                dict(valid, rows=[{'x': {'html': 'bad'}}]), dict(valid, html='<script>'),
                dict(valid, series=[{'label': 'a', 'points': [{'date': '2026-01-02', 'value': 2}]*2}])]:
        with pytest.raises(AnalysisFailure, match='Invalid result'):
            validate_result(json.dumps(bad))
    with pytest.raises(AnalysisFailure, match='2 MB'):
        validate_result(' ' * 2_000_001)


def history(symbol, offset=0):
    return {'bars': [{'time': 1767650400+i*86400, 'close': 100+i+offset} for i in range(35)],
            'fetched_at': '2026-02-15T00:00:00+00:00'}


async def test_dataset_common_dates_provenance_and_no_fill():
    def respond(req):
        result = history('AAPL')
        if 'MSFT' in req.url.path:
            result['bars'] = result['bars'][2:]
        return httpx.Response(200, json=result)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        data, sources = await fetch_dataset(Settings(_env_file=None), AnalysisInput(symbols=['AAPL','MSFT']), client)
        assert len(data['prices']) == 33
        assert data['prices'][0]['AAPL'] == 102
        assert len(sources) == 2 and all(s['provider'] == 'Alpaca IEX' for s in sources)
        assert 'code' not in data['input'] and data['adjustment'] == 'split'
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={'bars': [], 'fetched_at': ''}))) as client:
        with pytest.raises(AnalysisFailure, match='30 common'):
            await fetch_dataset(Settings(_env_file=None), AnalysisInput(), client)


async def test_runner_uploads_only_dataset_and_code_and_always_kills(tmp_path):
    store = Store(tmp_path); jobs = JobStore(store)
    job, token = jobs.claim(jobs.create(AnalysisInput())['id'])
    uploads, config, killed = {}, {}, []
    class Reader:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def __aiter__(self): yield b'{"summary":"Saved sandbox result","rows":[{"value":12}]}'
    class Files:
        async def write(self, path, content): uploads[path] = content
        async def get_info(self, path): return SimpleNamespace(size=30)
        async def read(self, path, **kwargs):
            assert kwargs['format'] == 'stream'
            return Reader()
    class Sandbox:
        sandbox_id = 'test-isolated-sandbox'
        files = Files()
        async def run_code(self, code, **kwargs):
            assert 'json.load' in code and kwargs['timeout'] <= 120
            return SimpleNamespace(logs=SimpleNamespace(stdout=['complete'], stderr=[]), error=None)
        async def kill(self): killed.append(True)
    async def create(**kwargs): config.update(kwargs); return Sandbox()
    settings = Settings(_env_file=None, e2b_api_key='secret-test-e2b', apca_api_key_id='secret-test-alpaca')
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=history('AAPL')))) as client:
        await execute_analysis(settings, jobs, job, token, create, client)
    saved = jobs.get(job['id'])
    assert saved['status'] == 'complete' and saved['result']['rows'][0]['value'] == 12
    assert config['allow_internet_access'] is False and config['network']['allow_public_traffic'] is False
    assert set(uploads) == {'/home/user/data.json', '/home/user/analysis.py'}
    assert 'secret-test' not in ''.join(uploads.values()) and killed
    assert saved['sources'] and saved['dataset']['prices']
    store.close()


async def test_result_stream_is_bounded_even_if_reported_file_size_is_zero():
    closed = []
    class Reader:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): closed.append(True)
        async def __aiter__(self):
            yield b' ' * 1_000_000
            yield b' ' * 1_000_001
    class Files:
        async def get_info(self, *args): return SimpleNamespace(size=0)
        async def read(self, *args, **kwargs): return Reader()
    with pytest.raises(AnalysisFailure, match='2 MB'):
        await read_result(Files())
    assert closed


@pytest.mark.parametrize('action', ['cancel', 'delete'])
async def test_cancellation_kills_running_sandbox_and_suppresses_result(tmp_path, action):
    store = Store(tmp_path); jobs = JobStore(store)
    job, token = jobs.claim(jobs.create(AnalysisInput())['id'])
    entered, killed = asyncio.Event(), []
    class Files:
        async def write(self, *args): pass
    class Sandbox:
        sandbox_id = 'cancel-me'
        files = Files()
        async def run_code(self, *args, **kwargs): entered.set(); await asyncio.Future()
        async def kill(self): killed.append(True)
    async def create(**kwargs): return Sandbox()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=history('AAPL')))) as client:
        task = asyncio.create_task(execute_analysis(Settings(_env_file=None), jobs, job, token, create, client))
        await asyncio.wait_for(entered.wait(), 5)
        getattr(jobs, action)(job['id'])
        await asyncio.wait_for(task, 4)
    if action == 'delete':
        assert jobs.get(job['id']) is None and jobs.claim(job['id']) is None
        assert jobs.update(job['id'], token=token, status='complete', result={'summary': 'late'}) is None
    else:
        assert jobs.get(job['id'])['status'] == 'cancelled' and not jobs.get(job['id'])['result']
    assert killed
    store.close()


def test_delete_thread_removes_messages_and_survives_restart(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    app = create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        key = client.post('/api/conversations').json()['id']
        app.state.store.save_message(key, 'user', {'text': 'remove this'})
        app.state.store.save_message(key, 'assistant', {'answer': {'summary': 'saved'}})
        assert client.delete(f'/api/conversations/{key}', headers={'Origin': 'https://evil.example'}).status_code == 403
        assert client.delete(f'/api/conversations/{key}').json()['deleted'] == key
        assert client.get(f'/api/conversations/{key}').status_code == 404
        assert app.state.store.db.execute('SELECT COUNT(*) FROM messages WHERE conversation=?', (key,)).fetchone()[0] == 0
    with TestClient(create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        assert client.get('/api/conversations').json()['conversations'] == []


def test_job_api_validation_status_exports_and_retry(tmp_path):
    app = create_app(Settings(_env_file=None, data_dir=tmp_path, e2b_api_key='test-key'), httpx.MockTransport(lambda _: httpx.Response(503)))
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        async def asset(s): return {'symbol': s}
        async def publish(key): pass
        app.state.jobs.market.asset, app.state.jobs.publish = asset, publish
        assert client.post('/api/analyses', json={'horizon': 500}).status_code == 422
        response = client.post('/api/analyses', json={'kind': 'risk', 'symbols': ['AAPL']})
        assert response.status_code == 202
        key = response.json()['id']
        assert client.get('/api/analyses').json()['analyses'][0]['id'] == key
        assert client.get(f'/api/analyses/{key}/download/script').status_code == 409
        assert client.post(f'/api/analyses/{key}/retry').status_code == 409
        assert client.post(f'/api/analyses/{key}/cancel').json()['status'] == 'cancelled'
        assert client.post(f'/api/analyses/{key}/retry').json()['status'] == 'queued'
        app.state.jobs.jobs.update(key, status='complete', result={'rows': [{'name': '=FORMULA()', 'number': -3}]})
        csv = client.get(f'/api/analyses/{key}/download/csv')
        assert "'=FORMULA()" in csv.text and '-3' in csv.text
        assert csv.headers['content-disposition'].endswith('.csv"')
        assert client.get('/api/analyses/nope').status_code == 404


@pytest.mark.parametrize('status', ['queued', 'running', 'retrying', 'complete', 'failed', 'cancelled'])
def test_delete_analysis_removes_all_saved_content_and_persists(tmp_path, status):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    app = create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        jobs = app.state.jobs.jobs
        key = jobs.create(AnalysisInput(), app.state.accounts.user(client.cookies.get('meridian_session'))['id'])['id']
        _, token = jobs.claim(key)
        jobs.update(key, status=status, result={'summary': 'saved result'}, dataset={'prices': []},
                    code='saved script', logs={'stdout': 'saved log'}, sources=[{'id': 'saved source'}])
        assert client.delete(f'/api/analyses/{key}', headers={'Origin': 'https://evil.example'}).status_code == 403
        response = client.delete(f'/api/analyses/{key}')
        assert response.status_code == 200 and response.json()['deleted'] == key
        assert jobs.get(key) is None and jobs.claim(key) is None
        assert jobs.update(key, token=token, allowed={'running'}, status='complete') is None
        assert client.get('/api/analyses').json()['analyses'] == []
        assert client.get(f'/api/analyses/{key}').status_code == 404
        assert client.get(f'/api/analyses/{key}/download/result').status_code == 404
        assert client.delete(f'/api/analyses/{key}').status_code == 404
    with TestClient(create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        assert client.get(f'/api/analyses/{key}').status_code == 404


def test_worker_transient_retries_are_bounded_and_permanent_errors_do_not_retry(tmp_path, monkeypatch):
    from backend.app import worker
    from celery.exceptions import Retry
    monkeypatch.setattr(worker, 'settings', Settings(_env_file=None, data_dir=tmp_path))
    store = Store(tmp_path); jobs = JobStore(store)
    key = jobs.create(AnalysisInput())['id']
    delays = []
    async def unavailable(*args, **kwargs):
        raise AnalysisFailure('Transient provider failure', True)
    def retry(**kwargs):
        delays.append(kwargs['countdown']); raise Retry()
    monkeypatch.setattr(worker, 'execute_analysis', unavailable)
    monkeypatch.setattr(worker.run_analysis, 'retry', retry)
    for expected in (1, 2):
        with pytest.raises(Retry):
            worker.run_analysis.run(key)
        assert jobs.get(key)['status'] == 'retrying'
        assert jobs.get(key)['attempts'] == expected
        jobs.update(key, retry_at=0)
    worker.run_analysis.run(key)
    assert jobs.get(key)['status'] == 'failed' and jobs.get(key)['attempts'] == 3
    assert delays == [10,20]
    async def invalid(*args, **kwargs):
        raise AnalysisFailure('Invalid Python result')
    monkeypatch.setattr(worker, 'execute_analysis', invalid)
    next_key = jobs.create(AnalysisInput())['id']
    worker.run_analysis.run(next_key)
    assert jobs.get(next_key)['status'] == 'failed' and jobs.get(next_key)['attempts'] == 1
    assert delays == [10,20]
    store.close()


def test_outbox_dispatch_and_abandoned_worker_detection(tmp_path, monkeypatch):
    import time
    from backend.app import worker
    from redis import Redis
    monkeypatch.setattr(worker, 'settings', Settings(_env_file=None, data_dir=tmp_path))
    store = Store(tmp_path); jobs = JobStore(store)
    queued = jobs.create(AnalysisInput())['id']
    abandoned = jobs.create(AnalysisInput())['id']; jobs.claim(abandoned)
    with jobs.db:
        jobs.db.execute('UPDATE analysis_jobs SET updated=?', (time.time()-1000,))
    dispatched, heartbeats = [], []
    class RedisStub:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def set(self, *args, **kwargs): heartbeats.append(args)
    monkeypatch.setattr(Redis, 'from_url', lambda *a, **kw: RedisStub())
    monkeypatch.setattr(worker.celery_app, 'send_task', lambda name, args, **kwargs: dispatched.append(args[0]))
    worker.dispatch_saved.run()
    assert dispatched == [queued] and heartbeats
    assert jobs.get(abandoned)['status'] == 'failed'
    assert 'Worker stopped' in jobs.get(abandoned)['error']
    store.close()


async def test_harness_limits_job_creation_and_retains_job_references(tmp_path):
    from google.genai import types
    from mcp import Client
    from backend.app.harness import Harness
    from backend.app.mcp_server import make_mcp
    store = Store(tmp_path)
    conversation = store.new_conversation()['id']
    store.save_message(conversation, 'user', {'text': 'Run risk analysis'})
    submitted = []
    class Jobs:
        async def submit(self, body):
            submitted.append(body)
            return {'id':'a'*32,'title':'Risk experiment','status':'queued'}
    server = make_mcp(lambda: None, lambda: Jobs())
    responses = 0
    inspect_context = False
    async def provider(contents, **config):
        nonlocal responses
        if config['structured']:
            text = '{"summary":"Analysis queued; open the card.","source_ids":[],"assumptions":[],"limitations":[]}'
            return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role='model',parts=[types.Part.from_text(text=text)]))])
        responses += 1
        if inspect_context:
            prior = '\n'.join(p.text or '' for c in contents if c.role=='model' for p in c.parts or [])
            assert 'a'*32 in prior and 'fetch current status' in prior
        parts = [types.Part.from_text(text='ready')]
        if responses == 1:
            parts = [types.Part(function_call=types.FunctionCall(name='start_analysis',args={'symbols':['AAPL'],'kind':kind})) for kind in ('risk','projection')]
        return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role='model',parts=parts))])
    harness = Harness(Settings(_env_file=None, data_dir=tmp_path),store,client_factory=lambda:Client(server),provider=provider)
    async def emit(event): pass
    harness.reserve(conversation)
    answer = await harness.run(conversation,'Run risk analysis',None,emit)
    assert len(submitted)==1 and answer['artifacts'][0]['kind']=='job'
    assert any('Only one background' in t.get('error','') for t in answer['traces'])
    inspect_context = True
    store.save_message(conversation,'user',{'text':'Show that result'})
    harness.reserve(conversation)
    await harness.run(conversation,'Show that result',None,emit)
    store.close()
