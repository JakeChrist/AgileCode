"""Exercise the diagnostics wire protocol alongside a streaming completion."""
import asyncio
import json

import httpx
import pytest
from websockets.asyncio.server import serve

from agilecode.adapters.lmstudio_timings import LMStudioTimings
from agilecode.adapters.model import OpenAICompatibleClient
from agilecode.core.types import ModelProfile


def runtime(line, model="loaded"):
    return {"type": "runtime.log", "modelIdentifier": model, "message": line, "pid": 42}


def timing(slot, task, speed):
    return (f"3.53.399.498 I slot print_timing: id  {slot} | task {task} | "
            f"n_gen = 134, tg = 44.00 t/s, tg_3s = {speed} t/s")


async def test_concurrent_slots_release_reuse_and_expiration(monkeypatch):
    clock = [5.0]
    monkeypatch.setattr("agilecode.adapters.lmstudio_timings.monotonic", lambda: clock[0])
    meter = LMStudioTimings("http://localhost", "loaded", None)
    monkeypatch.setattr(meter, "_listen", lambda: asyncio.sleep(60))
    try:
        meter._observe(runtime(timing(0, 31, 70.5), model="other"))
        meter._observe(runtime("slot print_timing: id 0 | task 31 | prompt eval time = 400 tokens per second"))
        meter._observe({"type": "llm.prediction.output", "output": timing(0, 31, 99)})
        assert meter.sample(1) is None
        meter._observe(runtime(timing(1, 32, 80.5) + "\n" + timing(2, 33, 40.5)))
        assert meter.sample(2) == 121
        assert meter.sample(1) is None
        meter._observe(runtime(timing(1, 34, 47).replace("n_gen", "n_decoded")))
        meter._observe(runtime("slot release: id 1 | task 32 | stop processing"))
        assert meter.sample(2) == 87.5
        meter._observe(runtime("slot release: id 2 | task 33 | stop processing"))
        assert meter.sample(1) == 47
        clock[0] += 5
        assert meter.sample(1) is None
    finally:
        await meter.close()


@pytest.mark.parametrize("authorized", [True, False])
async def test_final_usage_only_stream_with_lmstudio_diagnostics(authorized, monkeypatch):
    received = asyncio.Event()
    finish = asyncio.Event()
    connected = asyncio.Event()
    requests = []

    async def diagnostics(ws):
        requests.append((ws.request.path, json.loads(await ws.recv())))
        await ws.send(json.dumps({"success": authorized}))
        if authorized:
            requests.append(json.loads(await ws.recv()))
            await ws.send(json.dumps({"type": "channelSend", "channelId": 1, "message": {
                "type": "log", "log": {"timestamp": 1, "data": runtime(timing(1, 22, 124.5))},
            }}))
        connected.set()
        await ws.wait_closed()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"reasoning_content":"first"}}]}\n\n'
            received.set()
            await finish.wait()
            yield b'data: {"choices":[{"delta":{"content":"done"},"finish_reason":"stop"}]}\n\n'
            yield b'data: {"choices":[],"usage":{"prompt_tokens":8000,"completion_tokens":70}}\n\ndata: [DONE]\n\n'

    def handle(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "loaded"}]})
        if request.url.path == "/api/v1/models":
            return httpx.Response(200, json={"models": [{"loaded_instances": [
                {"id": "loaded", "config": {"context_length": 131072}}]}]})
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["stream_options"]["include_usage"]
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=Stream())

    monkeypatch.setenv("LM_TEST", "sk-lm-12345678:abcdefghijklmnopqrst")
    async with serve(diagnostics, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        client = OpenAICompatibleClient(httpx.MockTransport(handle))
        profile = ModelProfile(base_url=f"http://127.0.0.1:{port}/v1", model="loaded", api_key_env="LM_TEST")
        await client.resolve(profile)
        task = asyncio.create_task(client.stream(profile, [], []))
        try:
            await asyncio.wait_for(received.wait(), 3)
            assert client.generation_rate() == {"active": 1, "tokens_per_second": None}
            await asyncio.wait_for(connected.wait(), 3)
            assert requests[0] == ("/diagnostics", {"authVersion": 1, "clientIdentifier": "12345678",
                                                     "clientPasskey": "abcdefghijklmnopqrst"})
            if authorized:
                assert requests[1] == {"type": "channelCreate", "endpoint": "streamLogs", "channelId": 1}
                async with asyncio.timeout(3):
                    while client.generation_rate()["tokens_per_second"] is None:
                        await asyncio.sleep(0.01)
                assert client.generation_rate() == {"active": 1, "tokens_per_second": 124.5}
            else:
                assert client.generation_rate()["tokens_per_second"] is None
            finish.set()
            turn = await asyncio.wait_for(task, 3)
            assert turn.usage == {"prompt_tokens": 8000, "completion_tokens": 70}
            assert turn.message["content"] == "done"
            assert client.generation_rate() == {"active": 0, "tokens_per_second": None}
            assert not client._timings
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await client.close()
