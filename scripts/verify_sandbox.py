"""Live sandbox isolation, failure/retry, cancellation and generated-code checks.

Uses E2B credits; --with-chat also uses Gemini quota. Leaves labelled local results.
"""
import argparse
import asyncio
import json
import statistics

import httpx

from scripts.smoke_part3 import wait_job
from scripts.session import demo_login

ISOLATION_CODE = '''import json, os, socket, ssl, numpy, pandas
data = json.load(open('/home/user/data.json'))
names = ['E2B_API_KEY','APCA_API_KEY_ID','APCA_API_SECRET_KEY','GEMINI_API_KEY']
assert not any(os.environ.get(k) for k in names), 'Application credential in sandbox'
blocked = False
error_detail = ''
try:
    with socket.create_connection(('1.1.1.1',443),timeout=2) as connection:
        with ssl.create_default_context().wrap_socket(connection,server_hostname='one.one.one.one') as secure:
            secure.sendall(b'GET / HTTP/1.1\\r\\nHost: one.one.one.one\\r\\nConnection: close\\r\\n\\r\\n')
            response = secure.recv(128)
            blocked = not response.startswith(b'HTTP/')
except (OSError, ssl.SSLError) as error:
    blocked = True
    error_detail = type(error).__name__ + ': ' + str(error)[:180]
assert blocked, 'Outbound internet was reachable'
json.dump({'summary':'Live sandbox isolation checks passed.',
    'rows':[{'app_credentials_absent':True,'outbound_network_blocked':True,
             'numpy_available':True,'pandas_available':True,'network_probe':error_detail}],
    'metrics':[], 'series':[], 'assumptions':[], 'warnings':[]},
    open('/home/user/result.json','w'))
'''


async def until(client, key, predicate):
    async with asyncio.timeout(90):
        while True:
            response = await client.get(f'/api/analyses/{key}'); response.raise_for_status()
            job = response.json()
            if predicate(job): return job
            await asyncio.sleep(.5)


async def chat(client, key, text):
    final = None
    async with client.stream('POST', f'/api/conversations/{key}/messages', json={'text':text,'symbol':'AAPL'}) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if not line: continue
            event = json.loads(line)
            if event['type'] == 'tool': print('TOOL',event['trace']['name'],event['trace']['status'],flush=True)
            if event['type'] == 'done': final = event['message']
    assert final and final['status'] == 'complete', final and final.get('error')
    return final


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:3000')
    parser.add_argument('--with-chat', action='store_true')
    args = parser.parse_args()
    async with httpx.AsyncClient(base_url=args.url, timeout=180) as client:
        await demo_login(client)
        async def submit(code, title):
            response = await client.post('/api/analyses', json={'kind':'python','symbols':['AAPL'],'code':code,'title':title})
            response.raise_for_status(); return response.json()['id']
        key = await submit(ISOLATION_CODE, 'Verification: sandbox isolation')
        await wait_job(client,key)
        print('PASS actual outbound network denial, no application credentials, NumPy/pandas available',flush=True)
        key = await submit("raise ValueError('Expected verification failure')", 'Verification: expected Python failure')
        job = await until(client,key,lambda j:j['status'] in ('failed','complete'))
        assert job['status'] == 'failed' and job['attempts'] == 1 and 'ValueError' in job['error']
        response = await client.post(f'/api/analyses/{key}/retry'); response.raise_for_status()
        job = await until(client,key,lambda j:j['status'] in ('failed','complete'))
        assert job['status'] == 'failed' and job['attempts'] == 1
        print('PASS permanent Python error is saved without automatic retries; explicit retry executes saved inputs',flush=True)
        key = await submit('import time\ntime.sleep(30)', 'Verification: cancel running sandbox')
        job = await until(client,key,lambda j:j['stage']=='Executing Python in E2B' or j['status']=='failed')
        assert job['status'] == 'running' and job['sandbox_id']
        response = await client.post(f'/api/analyses/{key}/cancel'); response.raise_for_status()
        await asyncio.sleep(3)
        response = await client.get(f'/api/analyses/{key}'); response.raise_for_status()
        assert response.json()['status'] == 'cancelled' and response.json()['result'] is None
        print('PASS cancellation during real sandbox execution; no late result',flush=True)
        if args.with_chat:
            response = await client.post('/api/conversations'); response.raise_for_status(); key=response.json()['id']
            answer = await chat(client,key,
                'Use start_analysis with kind=python to calculate, for AAPL and MSFT, the arithmetic mean of the latest 20 observed daily closes and the immediately preceding 20. '
                'Use the uploaded /home/user/data.json price dataset. Write /home/user/result.json with a descriptive summary and rows containing exactly symbol, recent_mean, prior_mean and change_percent (100*(recent_mean/prior_mean-1)). '
                'Include assumptions and warnings. Do not use a preset; I explicitly want this custom Python calculation. Queue only one job.')
            cards=[a for a in answer['artifacts'] if a['kind']=='job']
            assert len(cards)==1
            job = await wait_job(client,cards[0]['data']['id'])
            assert job['input']['kind']=='python'
            for row in job['result']['rows']:
                closes=[p[row['symbol']] for p in job['dataset']['prices']]
                recent,prior=statistics.mean(closes[-20:]),statistics.mean(closes[-40:-20])
                assert abs(row['recent_mean']-recent)<.01 and abs(row['prior_mean']-prior)<.01
                assert abs(row['change_percent']-100*(recent/prior-1))<.01
            answer = await chat(client,key,f"Read the completed saved analysis {job['id']} using analysis_result and explain its calculated results with the source dates.")
            cards=[a for a in answer['artifacts'] if a['kind']=='job' and a['data'].get('status')=='complete']
            assert cards and cards[0]['sources']
            print('PASS Gemini-generated Python -> real E2B -> independently checked means/change -> MCP follow-up',flush=True)
            print('SAVED CUSTOM DEMO conversation',key,'analysis',job['id'],flush=True)


if __name__ == '__main__':
    asyncio.run(main())
