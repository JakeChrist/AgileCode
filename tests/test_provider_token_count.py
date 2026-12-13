"""Verify actual provider counts, exact request formatting, and failure boundaries."""
import json
from types import SimpleNamespace

import httpx
import pytest

from agilecode.adapters.model import ModelError, OpenAICompatibleClient
from agilecode.adapters.token_count import lmstudio_count, native_history, native_instance, TokenCountingError
from agilecode.core.context import ContextManager
from agilecode.core.types import ModelProfile


@pytest.mark.asyncio
async def test_direct_count_endpoint_gets_messages_tools_options_and_actual_count():
    seen = []
    messages = [{"role": "system", "content": "Instructions"},
                {"role": "assistant", "content": "A", "reasoning_content": "Not sent"},
                {"role": "user", "content": "Hello"}]
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]

    def handler(request):
        seen.append(request)
        if request.url.path == "/v1/chat/completions/input_tokens":
            body = json.loads(request.content)
            assert body["model"] == "loaded"
            assert body["tools"] == tools
            assert body["messages"][1] == {"role": "assistant", "content": "A"}
            assert body["temperature"] == 0.25
            return httpx.Response(200, json={"input_tokens": 1729})
        if request.url.path == "/props":
            return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 131072}})
        pytest.fail(f"Unexpected endpoint: {request.url.path}")

    client = OpenAICompatibleClient(httpx.MockTransport(handler))
    profile = ModelProfile(base_url="http://fixture/v1", model="loaded",
                           request_options={"temperature": 0.25})
    try:
        assert await client.count_prompt_tokens(profile, messages, tools) == 1729
        assert await client.count_prompt_tokens(profile, messages, tools) == 1729
        assert [request.url.path for request in seen] == [
            "/v1/chat/completions/input_tokens", "/props", "/v1/chat/completions/input_tokens"]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_llamacpp_template_and_token_ids_are_used_not_text_length():
    calls = []
    messages = [{"role": "user", "content": "abc"}]
    tools = [{"type": "function", "function": {"name": "run", "parameters": {"type": "object"}}}]

    def handler(request):
        calls.append(request.url.path)
        if request.url.path in {"/v1/chat/completions/input_tokens", "/api/v1/models"}:
            return httpx.Response(404)
        if request.url.path == "/apply-template":
            body = json.loads(request.content)
            assert body["messages"] == messages and body["tools"] == tools
            return httpx.Response(200, json={"prompt": "<BOS> rendered with tools " * 100})
        if request.url.path == "/tokenize":
            body = json.loads(request.content)
            assert body["content"].startswith("<BOS>")
            assert body["model"] == "loaded"
            assert body["add_special"] is True and body["parse_special"] is True
            return httpx.Response(200, json={"tokens": [1, 2, 3, 4, 5, 6, 7]})
        pytest.fail(f"Unexpected endpoint: {request.url.path}")

    client = OpenAICompatibleClient(httpx.MockTransport(handler))
    try:
        assert await client.count_prompt_tokens(ModelProfile(base_url="http://fixture/v1", model="loaded"),
                                                messages, tools) == 7
        assert calls == ["/v1/chat/completions/input_tokens", "/api/v1/models", "/apply-template", "/tokenize"]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_unsupported_or_disagreeing_counter_is_not_replaced_with_an_estimate():
    client = OpenAICompatibleClient(httpx.MockTransport(lambda request: httpx.Response(404)))
    profile = ModelProfile(base_url="http://fixture/v1", model="loaded")
    try:
        with pytest.raises(ModelError, match="no supported exact"):
            await client.count_prompt_tokens(profile, [{"role": "user", "content": "abc"}], [])
        assert "1729" in client.verify_prompt_tokens(profile, 1729, {"prompt_tokens": 1730})
        with pytest.raises(ModelError, match="1730"):
            await client.count_prompt_tokens(profile, [{"role": "user", "content": "abc"}], [])
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("unsupported_response", [
    "not_found", "method_not_allowed", "error_object", "empty_object",
    "invalid_count", "non_object", "not_json",
])
async def test_lmstudio_uses_loaded_instance_and_native_template_without_generation(monkeypatch, unsupported_response):
    import sys

    tools = [{"type": "function", "function": {"name": "inspect", "parameters": {"type": "object"}}}]
    messages = [{"role": "system", "content": "Pinned"}, {"role": "user", "content": "Inspect"},
                {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call1", "type": "function", "function": {"name": "inspect", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "call1", "content": "result"}]
    class Handle:
        identifier = "loaded-1"

        async def apply_prompt_template(self, history, opts):
            assert history == native_history(messages)
            assert opts == {"toolDefinitions": tools}
            return "the model-formatted request"

        async def count_tokens(self, formatted):
            assert formatted == "the model-formatted request"
            return 113

    class Client:
        # Match the released SDK 1.5.0 constructor, not the development API.
        def __init__(self, api_host=None):
            assert api_host == "fixture:1234"
            self.llm = self
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def list_loaded(self):
            return [Handle()]

    monkeypatch.setitem(sys.modules, "lmstudio", SimpleNamespace(AsyncClient=Client))

    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/api/v1/models":
            return httpx.Response(200, json={"models": [
                {"key": "key", "loaded_instances": [{"id": "loaded-1"}]}]})
        assert request.url.path == "/v1/chat/completions/input_tokens"
        return {
            "not_found": lambda: httpx.Response(404),
            "method_not_allowed": lambda: httpx.Response(405),
            "error_object": lambda: httpx.Response(200, json={"error": "Unsupported route"}),
            "empty_object": lambda: httpx.Response(200, json={}),
            "invalid_count": lambda: httpx.Response(200, json={"input_tokens": "113"}),
            "non_object": lambda: httpx.Response(200, json=[]),
            "not_json": lambda: httpx.Response(200, text="Unsupported route"),
        }[unsupported_response]()

    client = OpenAICompatibleClient(httpx.MockTransport(handler))
    try:
        profile = ModelProfile(base_url="http://fixture:1234/v1", model="key")
        assert await client.count_prompt_tokens(profile, messages, tools) == 113
        assert await client.count_prompt_tokens(profile, messages, tools) == 113
        # The native counter is selected once; never probe the unsupported
        # route again for each individual request.
        assert paths == ["/v1/chat/completions/input_tokens", "/api/v1/models"]
    finally:
        await client.close()


def test_lmstudio_unrepresentable_requests_and_ambiguous_instances_fail_explicitly():
    with pytest.raises(TokenCountingError, match="image/audio"):
        native_history([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}]}])
    with pytest.raises(TokenCountingError, match="multiple loaded instances"):
        native_instance({"models": [{"key": "same", "loaded_instances": [{"id": "a"}, {"id": "b"}]}]}, "same")


@pytest.mark.asyncio
async def test_trigger_uses_measured_tokens_and_recounts_compressed_request():
    manager = ContextManager()
    messages = [{"role": "system", "content": "Pinned"},
                {"role": "user", "content": "old"},
                {"role": "user", "content": "Latest"}]
    measurements = []
    oversized = False

    async def measure(items):
        measurements.append(items)
        if any(item.get("content") == "old" for item in items):
            return 910 if oversized else 899
        return 710 if any(item.get("content", "").startswith(manager.summary_prefix) for item in items) else 200

    async def measure_summary(text, target):
        return 100 if "old" in text else 10

    async def summarize(text):
        assert "old" in text and "Latest" not in text
        return "retained"

    result, budget = await manager.prepare(messages, 1000, summarize,
        count_tokens=measure, count_summary_tokens=measure_summary)
    assert not budget["compacted"] and budget["input_tokens"] == 899 and result == messages
    oversized = True
    result, budget = await manager.prepare(messages, 1000, summarize,
        count_tokens=measure, count_summary_tokens=measure_summary)
    assert budget["compacted"] and budget["input_tokens"] == 710
    assert budget["compaction_trigger_tokens"] == 900 and budget["compaction_target_tokens"] == 800
    assert result[0] == messages[0] and result[-1] == messages[-1]
    assert measurements[-1] == result


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 500])
async def test_count_endpoint_auth_and_server_errors_are_not_hidden_by_capability_fallback(status):
    paths = []
    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(status, json={"error": "provider failure"})

    client = OpenAICompatibleClient(httpx.MockTransport(handler))
    try:
        with pytest.raises(ModelError, match=f"HTTP {status}"):
            await client.count_prompt_tokens(
                ModelProfile(base_url="http://fixture/v1", model="loaded"),
                [{"role": "user", "content": "abc"}], [])
        assert paths == ["/v1/chat/completions/input_tokens"]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_success_status_with_no_count_and_no_exact_fallback_still_fails():
    client = OpenAICompatibleClient(httpx.MockTransport(
        lambda request: httpx.Response(200, json={"error": "Unsupported route"})))
    try:
        with pytest.raises(ModelError, match="no supported exact"):
            await client.count_prompt_tokens(
                ModelProfile(base_url="http://fixture/v1", model="loaded"),
                [{"role": "user", "content": "abc"}], [])
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("supports_auth", [False, True])
async def test_lmstudio_client_auth_compatibility(monkeypatch, supports_auth):
    import sys

    class Handle:
        identifier = "loaded"

        async def apply_prompt_template(self, history, opts):
            return "formatted"

        async def count_tokens(self, formatted):
            return 29

    opened = []

    class LegacyClient:
        def __init__(self, api_host=None):
            opened.append((api_host, None))
            self.llm = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def list_loaded(self):
            return [Handle()]

    class AuthClient(LegacyClient):
        def __init__(self, api_host=None, api_token=None):
            super().__init__(api_host)
            opened[-1] = (api_host, api_token)

    monkeypatch.setitem(sys.modules, "lmstudio", SimpleNamespace(
        AsyncClient=AuthClient if supports_auth else LegacyClient))
    profile = ModelProfile(base_url="http://fixture:1234/v1", model="loaded")
    messages = [{"role": "user", "content": "hello"}]
    assert await lmstudio_count(profile, "loaded", messages, []) == 29
    assert opened == [("fixture:1234", None)]
    if supports_auth:
        assert await lmstudio_count(profile, "loaded", messages, [], api_token="test-key") == 29
        assert opened[-1] == ("fixture:1234", "test-key")
    else:
        with pytest.raises(TokenCountingError, match="does not support the configured API token"):
            await lmstudio_count(profile, "loaded", messages, [], api_token="test-key")
        assert opened == [("fixture:1234", None)]


@pytest.mark.asyncio
async def test_lmstudio_native_error_identifies_failing_operation(monkeypatch):
    import sys

    class Handle:
        identifier = "loaded"

        async def apply_prompt_template(self, history, opts):
            raise TypeError("unsupported template argument")

    class Client:
        def __init__(self, api_host=None):
            self.llm = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def list_loaded(self):
            return [Handle()]

    monkeypatch.setitem(sys.modules, "lmstudio", SimpleNamespace(AsyncClient=Client))
    profile = ModelProfile(base_url="http://fixture:1234/v1", model="loaded")
    with pytest.raises(TokenCountingError, match="applying the loaded model's prompt template.*unsupported template argument"):
        await lmstudio_count(profile, "loaded", [{"role": "user", "content": "hello"}], [])
