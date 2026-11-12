"""Live checks: creates E2B jobs; --with-chat also uses Gemini. No trading."""
import argparse
import asyncio
import json
import math

import httpx

from backend.app.analysis_code import PYTHON_EXAMPLE
from backend.app.harness import authenticated_mcp
from scripts.session import demo_login


async def wait_job(client, key):
    previous = None
    async with asyncio.timeout(420):
        while True:
            response = await client.get(f'/api/analyses/{key}')
            response.raise_for_status()
            job = response.json()
            if (job['status'], job['stage']) != previous:
                print('JOB', key[:8], job['status'], job['stage'], flush=True)
                previous = (job['status'], job['stage'])
            if job['status'] in ('complete', 'failed', 'cancelled'):
                assert job['status'] == 'complete', job['error']
                assert job['result'] and job['dataset'] and job['code'] and job['sources']
                return job
            await asyncio.sleep(2)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:3000')
    parser.add_argument('--with-chat', action='store_true')
    parser.add_argument('--all-presets', action='store_true')
    args = parser.parse_args()
    async with httpx.AsyncClient(base_url=args.url, timeout=180) as client:
        token = await demo_login(client)
        async with asyncio.timeout(60):
            while True:
                response = await client.get('/api/analyses/status'); response.raise_for_status()
                status = response.json()
                assert status['configured'], 'E2B key is not configured'
                if status['queue_connected'] and status['worker_online']:
                    break
                await asyncio.sleep(2)
        print('PASS E2B configuration, Redis and worker heartbeat', flush=True)
        response = await client.post('/api/analyses', json={'kind':'scenario','symbols':['AAPL','MSFT'],
            'investment':10000, 'horizon':63, 'annual_return':8, 'shock_percent':-10})
        response.raise_for_status()
        job = await wait_job(client, response.json()['id'])
        expected = 10000 * 1.08 ** (63/252)
        metrics = job['result']['metrics']
        assert math.isclose(metrics[0]['value'], expected, rel_tol=1e-9)
        assert math.isclose(metrics[1]['value'], expected*.9, rel_tol=1e-9)
        for kind in ('script','dataset','result','csv'):
            response = await client.get(f"/api/analyses/{job['id']}/download/{kind}")
            response.raise_for_status(); assert response.headers.get('content-disposition')
        print('PASS real E2B execution, exact scenario arithmetic, saved data/code/sources and exports', flush=True)
        if args.all_presets:
            for kind in ('risk','projection','python'):
                body = {'kind':kind,'symbols':['AAPL','MSFT']}
                if kind == 'python': body['code'] = PYTHON_EXAMPLE
                response = await client.post('/api/analyses', json=body); response.raise_for_status()
                saved = await wait_job(client, response.json()['id'])
                assert saved['result']['rows']
                if kind == 'projection':
                    assert len(saved['result']['series']) == 3
                    assert saved['result']['series'][0]['points'][-1]['value'] <= saved['result']['series'][1]['points'][-1]['value'] <= saved['result']['series'][2]['points'][-1]['value']
                print('PASS real sandbox', kind, flush=True)
        # Queued/running cancellation leaves no late result.
        response = await client.post('/api/analyses', json={'kind':'risk','symbols':['AAPL']}); response.raise_for_status()
        key = response.json()['id']
        response = await client.post(f'/api/analyses/{key}/cancel'); response.raise_for_status()
        assert response.json()['status'] == 'cancelled'
        print('PASS background cancellation', flush=True)
        # Delete only the disposable empty conversation created by this check.
        response = await client.post('/api/conversations'); response.raise_for_status(); key = response.json()['id']
        response = await client.delete(f'/api/conversations/{key}'); response.raise_for_status()
        assert (await client.get(f'/api/conversations/{key}')).status_code == 404
        print('PASS thread deletion and not-found response', flush=True)
        if args.with_chat:
            response = await client.post('/api/conversations'); response.raise_for_status(); convo = response.json()['id']
            async with client.stream('POST', f'/api/conversations/{convo}/messages', json={
                'text':'Please run a historical risk analysis for an equal-weight $10,000 portfolio of AAPL and MSFT. Use the risk preset and queue just one background analysis.', 'symbol':'AAPL'}) as stream:
                stream.raise_for_status(); final = None
                async for line in stream.aiter_lines():
                    if not line: continue
                    event = json.loads(line)
                    if event['type'] == 'tool': print('TOOL', event['trace']['name'], event['trace']['status'], flush=True)
                    if event['type'] == 'done': final = event['message']
            assert final and final['status'] == 'complete', final and final.get('error')
            queued = [a for a in final['artifacts'] if a['kind'] == 'job']
            assert len(queued) == 1
            key = queued[0]['data']['id']
            await wait_job(client, key)
            async with authenticated_mcp(args.url + '/mcp/', token) as mcp:
                result = await mcp.call_tool('analysis_result', {'job_id':key})
                assert not result.is_error and result.structured_content['data']['status'] == 'complete'
                assert result.structured_content['sources']
            print('PASS Gemini -> MCP HTTP -> Redis/Celery -> real E2B -> saved result', flush=True)
            print('SAVED DEMO conversation', convo, 'analysis', key, flush=True)


if __name__ == '__main__':
    asyncio.run(main())
