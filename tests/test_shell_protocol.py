import asyncio
import json
from pathlib import Path
import pytest
import httpx
from agilecode.adapters.workspace import Workspace
from agilecode.adapters.shell import PersistentShell, shell_environment
from agilecode.adapters.model import OpenAICompatibleClient,StreamAssembler,ModelError
from agilecode.core.types import ModelProfile,AccessDenied


@pytest.mark.asyncio
async def test_persistent_shell_cwd_environment_function_stdin_and_exit(tmp_path):
    work=tmp_path/"work";work.mkdir();(work/"src").mkdir()
    shell=PersistentShell(Workspace(work,work,tmp_path/"global"))
    try:
        await shell.execute("export PERSISTENT_VALUE=hello")
        await shell.execute("cd src")
        assert (await shell.execute("printf '%s:%s' \"$PERSISTENT_VALUE\" \"$PWD\"")).output==f"hello:{work}/src"
        await shell.execute("greet() { printf 'persisted'; }")
        assert (await shell.execute("greet")).output=="persisted"
        assert (await shell.execute("false")).exit_code==1
        command=asyncio.create_task(shell.execute("read -r value; printf '%s' \"$value\""))
        for _ in range(100):
            if shell.current:break
            await asyncio.sleep(.005)
        await shell.send_input("interactive answer\n")
        assert (await asyncio.wait_for(command,3)).output=="interactive answer"
        with pytest.raises(AccessDenied):await shell.execute("cd ../..")
    finally:await shell.close()


@pytest.mark.asyncio
async def test_shell_cancellation_resets_state_and_stops_owned_group(tmp_path):
    shell=PersistentShell(Workspace(tmp_path,tmp_path,tmp_path))
    try:
        await shell.execute("export TEMP_VALUE=before")
        task=asyncio.create_task(shell.execute("sleep 60"))
        await asyncio.sleep(.1);task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        assert shell.process is None or shell.process.returncode is not None
        assert (await shell.execute("printf '%s' \"$TEMP_VALUE\"")).output==""
    finally:await shell.close()


def test_command_guard_is_containment_only(tmp_path):
    from agilecode.adapters.guard import CommandGuard

    work=tmp_path/"work";work.mkdir()
    guard=CommandGuard(Workspace(work,work,tmp_path/"global"))

    assert guard.validate("python -c \"print('ok')\"", work).decision=="ok"
    assert guard.validate("for x in a b; do echo $x; done", work).decision=="ok"
    assert guard.validate("cd ..", work).decision=="block"
    assert guard.validate("printf x > ../outside.txt", work).decision=="block"


def test_dedicated_git_tool_uses_containment_not_read_only_whitelist(tmp_path):
    import shlex
    from agilecode.adapters.guard import CommandGuard
    from agilecode.application.services.git_commands import validate_git_command

    work = tmp_path / "work"
    work.mkdir()
    (work / "subdir").mkdir()
    guard = CommandGuard(Workspace(work, work, tmp_path / "global"))
    for command in ("git clean -nd", "git clean -fd -- build/",
                    "git add app.py", "git -C subdir clean -fd"):
        argv = validate_git_command(command)
        assert guard.validate_git(argv, work).decision == "ok"
    for command in ("git -C .. clean -fd", "git -C subdir -C ../.. clean -fd",
                    "git --work-tree=.. clean -fd"):
        assert guard.validate_git(shlex.split(command), work).decision == "block"
    assert guard.validate("git clean -fd", work).decision == "ok"
    assert guard.validate("git fetch", work).decision == "block"
    with pytest.raises(AccessDenied):
        validate_git_command("git fetch")


def test_shell_does_not_inherit_endpoint_credentials(monkeypatch):
    monkeypatch.setenv("LOCAL_API_KEY","sensitive");monkeypatch.setenv("GIT_WORK_TREE","/wrong")
    env=shell_environment();assert "LOCAL_API_KEY" not in env and "GIT_WORK_TREE" not in env


def test_stream_assembler_interleaved_calls_and_reasoning():
    stream=StreamAssembler()
    chunks=[
        {"choices":[{"delta":{"reasoning_content":"Visible returned reasoning","tool_calls":[{"index":0,"id":"a","function":{"name":"read_","arguments":"{\"path\":"}},{"index":1,"id":"b","function":{"name":"git_command","arguments":"{"}}]}}]},
        {"choices":[{"delta":{"tool_calls":[{"index":1,"function":{"arguments":"}"}},{"index":0,"function":{"name":"file","arguments":"\"app.py\"}"}}]}}]},
        {"model":"local","choices":[{"delta":{},"finish_reason":"tool_calls"}]},
        {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":8}}
    ]
    for chunk in chunks:stream.feed(chunk)
    result=stream.finish()
    assert result.message["tool_calls"][0]["function"]["name"]=="read_file"
    assert json.loads(result.message["tool_calls"][0]["function"]["arguments"])["path"]=="app.py"
    assert result.message["reasoning_content"]=="Visible returned reasoning"
    assert result.usage["prompt_tokens"]==5


@pytest.mark.parametrize("finish",[None,"length","content_filter"])
def test_incomplete_or_filtered_stream_never_yields_executable_turn(finish):
    assembler=StreamAssembler();assembler.feed({"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call","function":{"name":"write_file","arguments":"{}"}}]},"finish_reason":finish}]})
    with pytest.raises(ModelError):assembler.finish()


@pytest.mark.asyncio
async def test_openai_compatible_sse_preserves_base_prefix_and_unknown_usage():
    requests=[]
    async def handle(request):
        requests.append(request)
        if request.method=="GET":
            assert request.url.path=="/prefix/v1/models"
            return httpx.Response(200,json={"data":[{"id":"loaded-model","context_length":32768}]})
        data={"choices":[{"delta":{"content":"Hello"},"finish_reason":"stop"}],"model":"served"}
        return httpx.Response(200,headers={"Content-Type":"text/event-stream"},text="data: "+json.dumps(data)+"\n\ndata: [DONE]\n\n")
    client=OpenAICompatibleClient(httpx.MockTransport(handle))
    try:
        profile=await client.resolve(ModelProfile(base_url="http://localhost:9999/prefix/v1"))
        assert profile.model=="loaded-model"
        assert await client.context_window(profile)==32768
        events=[];turn=await client.stream(profile,[{"role":"user","content":"hi"}],[],lambda *event:events.append(event))
        assert turn.message["content"]=="Hello" and turn.usage is None
        assert requests[-1].url.path=="/prefix/v1/chat/completions"
        assert events==[("text","Hello")]
    finally:await client.close()


@pytest.mark.asyncio
async def test_multiple_models_require_explicit_selection():
    client=OpenAICompatibleClient(httpx.MockTransport(lambda request:httpx.Response(200,json={"data":[
        {"id":"a","context_length":8192},{"id":"b","context_length":16384}
    ]})))
    try:
        with pytest.raises(ModelError,match="Select a model"):await client.resolve(ModelProfile())
        selected=await client.resolve(ModelProfile(model="b"))
        assert selected.model=="b"
        assert await client.context_window(selected)==16384
    finally:await client.close()


@pytest.mark.asyncio
async def test_resolve_requires_loaded_context_metadata_not_training_maximum():
    def handle(request):
        if request.url.path=="/v1/models":
            return httpx.Response(200,json={"data":[{"id":"local","max_context_length":131072}]})
        return httpx.Response(404)

    client=OpenAICompatibleClient(httpx.MockTransport(handle))
    try:
        with pytest.raises(ModelError,match="did not report the loaded context window"):
            await client.resolve(ModelProfile(model="local"))
    finally:await client.close()


@pytest.mark.asyncio
async def test_model_client_does_not_serialize_requests():
    active=0;maximum=0
    async def handle(request):
        nonlocal active,maximum
        active+=1;maximum=max(maximum,active);await asyncio.sleep(.05);active-=1
        return httpx.Response(200,json={"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]})
    client=OpenAICompatibleClient(httpx.MockTransport(handle));profile=ModelProfile(model="local")
    try:
        await asyncio.gather(*(client.stream(profile,[{"role":"user","content":"hi"}],[]) for _ in range(4)))
        assert maximum==4
    finally:await client.close()


@pytest.mark.asyncio
async def test_model_error_redacts_configured_key(monkeypatch):
    monkeypatch.setenv("TEST_MODEL_KEY","secret_value")
    client=OpenAICompatibleClient(httpx.MockTransport(lambda r:httpx.Response(400,text="bad secret_value")))
    try:
        with pytest.raises(ModelError) as exc:await client.stream(ModelProfile(model="m",api_key_env="TEST_MODEL_KEY"),[],[])
        assert "secret_value" not in str(exc.value) and "[REDACTED]" in str(exc.value)
    finally:await client.close()


@pytest.mark.asyncio
async def test_model_transport_cancellation_closes_real_socket_without_terminal_reply(monkeypatch):
    """Actual HTTP/SSE lifecycle only, with no generated model decisions or success reply."""
    for name in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    accepted, disconnected = asyncio.Event(), asyncio.Event()
    handlers = set()
    async def keep_stream_open(reader, writer):
        handlers.add(asyncio.current_task())
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            size = next(int(line.split(b":", 1)[1]) for line in headers.split(b"\r\n")
                        if line.lower().startswith(b"content-length:"))
            await reader.readexactly(size)
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n: open\n\n")
            await writer.drain()
            accepted.set()
            assert await reader.read() == b""
            disconnected.set()
        finally:
            writer.close()
            await writer.wait_closed()
            handlers.discard(asyncio.current_task())
    server = await asyncio.start_server(keep_stream_open, "127.0.0.1", 0)
    client = OpenAICompatibleClient()
    task = None
    try:
        port = server.sockets[0].getsockname()[1]
        profile = ModelProfile(base_url=f"http://127.0.0.1:{port}/v1", model="transport-only")
        task = asyncio.create_task(client.stream(profile, [], []))
        await asyncio.wait_for(accepted.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        await asyncio.wait_for(disconnected.wait(), 2)
    finally:
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await client.close()
        server.close(); await server.wait_closed()
        if handlers:
            await asyncio.gather(*handlers, return_exceptions=True)


@pytest.mark.asyncio
async def test_shell_close_waits_for_term_ignoring_background_descendant(tmp_path):
    from agilecode.adapters.processes import live_group_members
    shell = PersistentShell(Workspace(tmp_path, tmp_path, tmp_path))
    try:
        await shell.execute("(trap '' TERM; echo $$ > child-ready; sleep 60) >/dev/null 2>&1 &", internal=True)
        process = shell.process
        async with asyncio.timeout(2):
            while len(live_group_members(process.pid)) < 2:
                await asyncio.sleep(.01)
        await shell.close()
        assert process.returncode is not None
        assert not live_group_members(process.pid)
        # Repeated cleanup must not rediscover ownership from a recycled PID.
        await shell.close()
    finally:
        await shell.close()
