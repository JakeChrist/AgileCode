import asyncio
import json
import re
import sys
from pathlib import Path
import httpx
import pytest
from agilecode.adapters.mcp import McpService,McpConnection
from agilecode.adapters.model import StreamAssembler,ModelError,ContextWindowChanged,OpenAICompatibleClient
from agilecode.core.types import McpServerConfig,Settings,AgileCodeError,ModelProfile
from agilecode.core.application import Application
from conftest import ScriptClient,git
from test_git_recovery import setup_run

@pytest.mark.asyncio
async def test_mcp_stdio_handshake_roots_pagination_tools_resources(tmp_path):
    server=Path(__file__).parents[1]/'examples/mcp_echo_server.py'
    config=McpServerConfig(id='echo',transport='stdio',command=sys.executable,args=[str(server)],enabled=True,scope='ticket')
    service=McpService([config],tmp_path)
    try:
        await service.discover()
        assert not service.errors,service.errors
        assert len(service.tools)==1
        alias=next(iter(service.tools));out=await service.call(alias,{'text':'hello'})
        assert out['content'][0]['text']=='hello'
        assert out['content'][1]['text']=='cwd='+str(tmp_path)
        assert service.resources[0]['uri']=='memory://example'
        content=await service.read_resource('echo','memory://example')
        assert content['contents'][0]['text'].startswith('This is a read-only')
    finally:await service.close()
    assert not service.connections

@pytest.mark.asyncio
async def test_mcp_http_sse_and_session_headers(tmp_path,monkeypatch):
    original=httpx.AsyncClient;requests=[]
    async def handle(request):
        requests.append(request)
        if request.method=='DELETE':return httpx.Response(200,json={})
        payload=json.loads(request.content)
        if 'id' not in payload:return httpx.Response(202)
        if payload['method']=='initialize':
            return httpx.Response(200,headers={'Mcp-Session-Id':'test-session'},json={'jsonrpc':'2.0','id':payload['id'],'result':{'protocolVersion':'2025-03-26','capabilities':{},'serverInfo':{'name':'fixture'}}})
        assert request.headers['Mcp-Session-Id']=='test-session'
        event={'jsonrpc':'2.0','id':payload['id'],'result':{'tools':[]}}
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},text='data: '+json.dumps(event)+'\n\n')
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    connection=McpConnection(McpServerConfig(id='remote',transport='http',url='http://localhost/mcp',enabled=True),tmp_path)
    try:
        await connection.start()
        assert await connection.list_items('tools/list','tools')==[]
    finally:await connection.close()
    assert requests[-1].method=='DELETE'

@pytest.mark.asyncio
async def test_mcp_disabled_server_is_not_launched(tmp_path):
    service=McpService([McpServerConfig(id='off',transport='stdio',command='does-not-exist',enabled=False)],tmp_path)
    await service.discover();assert not service.errors and not service.connections

@pytest.mark.asyncio
async def test_real_http_protocol_demo(tmp_path):
    sys.path.insert(0,str(Path(__file__).parents[1]/'examples'))
    from demo import exercise
    result=await exercise(tmp_path/'demo',tmp_path/'global')
    assert result['state']=='Done'
    assert [step['step_id'] for step in result['steps']]==[
        'understand','requirements','architecture','plan','implement',
        'verify_design','verify','review','commit',
    ]
    assert all(step['status']=='completed' for step in result['steps'])
    assert result['http_requests']>=16

@pytest.mark.asyncio
async def test_pm_resolves_actual_conflict_without_repeating_procedure(repository,tmp_path):
    app,ticket,run=await setup_run(repository,tmp_path/'global',ScriptClient())
    try:
        done=await app.wait_for_run(run['id']);assert done['state']=='completed',done
        (repository/'app.py').write_text('def answer():\n    return 1  # target annotation\n')
        git(repository,'add','app.py');git(repository,'commit','-m','Add target annotation')
        old=git(repository,'rev-parse','HEAD')
        candidate=await app.prepare_integration(ticket['id'])
        if candidate['state']=='awaiting_review':
            candidate=await app.approve_integration(candidate['id'],candidate['candidate_oid'],candidate['target_oid'])
        assert candidate['state']=='blocked',candidate
        assert git(repository,'rev-parse','HEAD')==old
        pm=app.project_manager
        assert (await pm._get_merge_conflicts({'ticket':ticket['id']},'inspect'))['conflicts']==['app.py']
        versions=await pm._get_merge_conflicts({'ticket':ticket['id'],'path':'app.py'},'read')
        sides = [versions['versions'][side]['content'] for side in ('ours', 'theirs')]
        assert any('target annotation' in content for content in sides)
        assert any('return 2' in content for content in sides)
        resolution=await pm._resolve_merge_conflicts({'ticket':ticket['id'],'path':'app.py','resolution':'content',
            'content':'def answer():\n    return 2  # target annotation\n'},'resolve')
        assert not resolution['remaining']
        latest=await app.find_ticket(ticket['id'])
        await app.edit_ticket(ticket['id'],expected_revision=latest['revision'],merge_auto=True)
        (repository/'parallel.txt').write_text('parallel work\n')
        git(repository,'add','parallel.txt');git(repository,'commit','-m','Parallel change')
        result=await pm._retry_integration({'ticket':ticket['id']},'retry')
        assert result['state']=='Done',result
        assert (repository/'parallel.txt').read_text()=='parallel work\n'
        assert (repository/'app.py').read_text()=='def answer():\n    return 2  # target annotation\n'
        assert (await app.find_ticket(ticket['id']))['state']=='Done'
        assert not await app.store.query("SELECT * FROM attempts WHERE run_id=? AND phase<>'development'",(run['id'],))
    finally:await app.close()

class FalsePass(ScriptClient):
    def action(self,messages):
        if re.search(r'CURRENT STEP: .*?\(verify\)',messages[0]['content']):
            return 'finish_step',{'status':'PASS','summary':'Pretend tests passed','output':'No actual evidence supplied.'}
        return super().action(messages)

@pytest.mark.asyncio
async def test_engine_rejects_verification_without_evidence(repository,tmp_path):
    app,ticket,run=await setup_run(repository,tmp_path/'global',FalsePass())
    try:
        done=await app.wait_for_run(run['id'])
        assert done['state']=='paused',done
        assert done['final_oid'] is None
        assert git(Path(run['workspace']),'rev-parse','HEAD')==run['base_oid']
        assert (await app.find_ticket(ticket['id']))['state']=='In Progress'
    finally:await app.close()

@pytest.mark.asyncio
async def test_automatic_merge_policy_independent_of_full_tool_autonomy(repository,tmp_path):
    app,ticket,run=await setup_run(repository,tmp_path/'global',auto=True)
    try:
        done=await app.wait_for_run(run['id'])
        if ticket['id'] in app.integration_tasks:await app.integration_tasks[ticket['id']]
        assert (await app.find_ticket(ticket['id']))['state']=='Done'
        assert (repository/'app.py').read_text().endswith('return 2\n')
    finally:await app.close()


def test_length_finish_is_partial_text_not_protocol_failure():
    assembler=StreamAssembler()
    assembler.feed({"choices":[{"index":0,"delta":{"reasoning_content":"Thinking. ","content":"Partial answer"},"finish_reason":"length"}]})
    turn=assembler.finish()
    assert turn.finish_reason=="length"
    assert turn.message["content"]=="Partial answer"
    assert turn.message["reasoning_content"]=="Thinking. "


def test_length_finish_never_exposes_truncated_tool_call():
    assembler=StreamAssembler()
    assembler.feed({"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call-1","function":{"name":"read_file","arguments":"{\\\"path\\\":"}}]},"finish_reason":"length"}]})
    with pytest.raises(ModelError,match="output-token limit"):
        assembler.finish()


@pytest.mark.asyncio
async def test_model_request_does_not_impose_max_tokens():
    captured={}
    async def handle(request):
        captured.update(json.loads(request.content))
        return httpx.Response(200,headers={"Content-Type":"application/json"},json={
            "id":"response-1",
            "model":"fixture",
            "choices":[{"index":0,"message":{"content":"ok"},"finish_reason":"stop"}]
        })
    client=OpenAICompatibleClient(transport=httpx.MockTransport(handle))
    try:
        profile=ModelProfile(model="fixture")
        turn=await client.stream(profile,[{"role":"user","content":"hello"}],[])
        assert turn.message["content"]=="ok"
        assert "max_tokens" not in captured
        assert "max_completion_tokens" not in captured
    finally:
        await client.close()



@pytest.mark.asyncio
async def test_resolved_model_context_window_is_cached_for_client_session():
    metadata_requests = 0

    async def handle(request):
        nonlocal metadata_requests
        if request.url.path.endswith('/models'):
            metadata_requests += 1
            return httpx.Response(200, json={
                'data': [{'id': 'fixture', 'context_length': 32768}]
            })
        raise AssertionError(f'unexpected request: {request.method} {request.url}')

    client = OpenAICompatibleClient(transport=httpx.MockTransport(handle))
    try:
        profile = ModelProfile(base_url='http://localhost:1234/v1', model='fixture')
        resolved = await client.resolve(profile)
        assert await client.context_window(resolved) == 32768
        assert await client.context_window(resolved) == 32768
        assert metadata_requests == 1
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_context_rejection_invalidates_cached_provider_metadata():
    metadata_requests = 0
    reported_context = 32768

    async def handle(request):
        nonlocal metadata_requests
        if request.url.path.endswith('/models'):
            metadata_requests += 1
            return httpx.Response(200, json={
                'data': [{'id': 'fixture', 'context_length': reported_context}]
            })
        if request.url.path.endswith('/chat/completions'):
            return httpx.Response(
                400,
                json={'error': {'message': 'Prompt exceeds the context window for the loaded model.'}},
            )
        raise AssertionError(f'unexpected request: {request.method} {request.url}')

    client = OpenAICompatibleClient(transport=httpx.MockTransport(handle))
    try:
        profile = await client.resolve(
            ModelProfile(base_url='http://localhost:1234/v1', model='fixture')
        )
        assert await client.context_window(profile) == 32768
        with pytest.raises(ContextWindowChanged):
            await client.stream(profile, [{'role': 'user', 'content': 'hello'}], [])
        reported_context = 16384
        assert await client.context_window(profile) == 16384
        assert metadata_requests == 2
    finally:
        await client.close()


class MidStepContextChangeClient(ScriptClient):
    def __init__(self):
        super().__init__()
        self.context = 32768
        self.changed = False
        self.context_reads = 0

    async def context_window(self, profile):
        self.context_reads += 1
        return self.context

    async def stream(self, profile, messages, tools, on_delta):
        system = messages[0].get('content') or ''
        has_tool_result = any(message.get('role') == 'tool' for message in messages)
        if '(implement)' in system and has_tool_result and not self.changed:
            self.changed = True
            self.context = 16384
            raise ContextWindowChanged('loaded model context changed')
        return await super().stream(profile, messages, tools, on_delta)


@pytest.mark.asyncio
async def test_mid_step_context_change_refreshes_and_retries_without_pausing(repository, tmp_path):
    client = MidStepContextChangeClient()
    app, ticket, run = await setup_run(repository, tmp_path/'global', client)
    try:
        result = await asyncio.wait_for(app.wait_for_run(run['id']), 30)
        assert client.changed
        assert result['state'] == 'completed', result
        interrupted = await app.store.query(
            "SELECT * FROM requests WHERE status='interrupted' AND error LIKE '%context changed%'"
        )
        assert len(interrupted) == 1
    finally:
        await app.close()


async def test_mcp_cancel_waiter_does_not_stop_active_request_and_owned_cancel_restarts(tmp_path):
    """Real local stdio/process lifecycle; no model or provider behavior is simulated."""
    from agilecode.adapters.processes import live_group_members
    server = tmp_path / 'held_mcp.py'
    server.write_text('''import json, sys, pathlib, subprocess
for line in sys.stdin:
    request = json.loads(line)
    if 'id' not in request:
        continue
    if request['method'] == 'tools/call':
        subprocess.Popen(['bash', '-c', "trap '' TERM; sleep 60"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pathlib.Path('entered').write_text('ready')
        import time
        time.sleep(60)
    result = {'protocolVersion': '2025-03-26'} if request['method'] == 'initialize' else {'tools': []}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
''')
    connection = McpConnection(McpServerConfig(id='held', transport='stdio', command=sys.executable,
        args=[str(server)], enabled=True, timeout_seconds=None), tmp_path)
    active = queued = None
    try:
        await connection.start()
        process = connection.process
        active = asyncio.create_task(connection.request('tools/call', {'name': 'held', 'arguments': {}}))
        async with asyncio.timeout(2):
            while not (tmp_path / 'entered').exists():
                await asyncio.sleep(.01)
        queued = asyncio.create_task(connection.request('tools/list', {}))
        await asyncio.sleep(0)
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        assert process.returncode is None and not active.done()
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(active, 4)
        assert connection.process is None and not live_group_members(process.pid)
        assert await connection.request('tools/list', {}) == {'tools': []}
        assert connection.process.pid != process.pid
    finally:
        for task in (queued, active):
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await connection.close()
        await connection.close()


async def test_mcp_http_cancel_notification_is_not_stop_acknowledgment(tmp_path, monkeypatch):
    from agilecode.application.cancellation import CancellationToken, bind_cancellation
    entered = asyncio.Event()
    requests = []
    original = httpx.AsyncClient
    async def handle(request):
        if request.method == 'DELETE':
            return httpx.Response(200)
        payload = json.loads(request.content)
        requests.append(payload)
        if payload['method'] == 'tools/call':
            entered.set()
            await asyncio.Future()
        return httpx.Response(202)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    connection = McpConnection(McpServerConfig(id='remote', transport='http', url='http://localhost/mcp', enabled=True), tmp_path)
    connection.http = httpx.AsyncClient()
    connection.initialized = True
    token = CancellationToken()
    try:
        with bind_cancellation(token):
            task = asyncio.create_task(connection.request('tools/call', {'name': 'held', 'arguments': {}}))
            await entered.wait()
            token.cancel('input')
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert requests[-1] == {'jsonrpc': '2.0', 'method': 'notifications/cancelled',
            'params': {'requestId': requests[0]['id'], 'reason': 'Request cancelled by client'}}
        assert token.termination_errors and 'no confirmed cancellation result' in token.termination_errors[0]
    finally:
        await connection.close()
