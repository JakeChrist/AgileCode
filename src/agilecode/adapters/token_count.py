"""Provider-native counting of the exact outgoing chat prompt.

Never tokenize JSON representations of chat requests, infer token counts from
characters or bytes, load a model, or generate a probe completion.
"""
from __future__ import annotations

import asyncio
import inspect
import json
from urllib.parse import quote, urlsplit

import httpx


class TokenCountingError(RuntimeError):
    """The provider cannot supply an exact count for this request."""


def request_body(profile, messages, tools):
    body = dict(profile.request_options)
    body.update(model=profile.model, messages=messages, stream=True)
    if tools:
        body["tools"] = list(tools)
    return body


def text_only(messages):
    return all(
        message.get("content") is None or isinstance(message["content"], str)
        or isinstance(message["content"], list) and all(
            isinstance(part, dict) and part.get("type") == "text"
            and isinstance(part.get("text"), str) for part in message["content"]
        )
        for message in messages
    )


def native_history(messages):
    """Translate the documented OpenAI message fields to LM Studio SDK history."""
    if not text_only(messages):
        raise TokenCountingError("LM Studio's text tokenizer cannot measure image/audio tokens. "
                                 "This request needs an exact multimodal chat-token-count endpoint.")
    history = []
    for message in messages:
        role = message.get("role")
        if role not in {"system", "user", "assistant", "tool"} or message.get("reasoning_content") or message.get("name"):
            raise TokenCountingError("LM Studio's native prompt-template API cannot faithfully represent "
                                     "this message role, name or round-tripped reasoning.")
        content = message.get("content")
        if role == "tool":
            if not isinstance(content, str) or not isinstance(message.get("tool_call_id"), str):
                raise TokenCountingError("LM Studio token counting requires a text tool result and its call ID.")
            parts = [{"type": "toolCallResult", "content": content,
                      "toolCallId": message["tool_call_id"]}]
        else:
            parts = ([{"type": "text", "text": content}] if isinstance(content, str)
                     else [{"type": "text", "text": part["text"]} for part in (content or [])])
            if message.get("tool_calls") and role != "assistant":
                raise TokenCountingError("Non-assistant tool calls cannot be represented in LM Studio history.")
            for call in message.get("tool_calls") or []:
                try:
                    function = call["function"]
                    args = json.loads(function["arguments"])
                    if call.get("type") != "function" or not isinstance(args, dict):
                        raise ValueError("not a function with object arguments")
                    parts.append({"type": "toolCallRequest", "toolCallRequest": {
                        "type": "function", "id": call["id"], "name": function["name"],
                        "arguments": args}})
                except (KeyError, TypeError, ValueError):
                    raise TokenCountingError("LM Studio cannot count a malformed historical function call "
                                             "through its native structured-history API.") from None
        history.append({"role": role, "content": parts})
    return {"messages": history}


def native_instance(data, selected):
    """Only match a currently loaded instance; never choose an arbitrary model."""
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    matches = []
    for model in data["models"]:
        if not isinstance(model, dict):
            continue
        for instance in model.get("loaded_instances") or []:
            if not isinstance(instance, dict) or not isinstance(instance.get("id"), str):
                continue
            if instance["id"] == selected:
                return instance["id"]
            if model.get("key") == selected:
                matches.append(instance["id"])
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise TokenCountingError("The selected LM Studio model key matches multiple loaded instances. "
                                 "Select a specific loaded instance to count tokens accurately.")
    return None


async def lmstudio_count(profile, instance, messages, tools, *, api_token=None):
    """Use the already loaded model's own chat template and tokenizer."""
    parsed = urlsplit(profile.base_url)
    if parsed.scheme != "http" or parsed.path.rstrip("/") not in {"", "/v1"}:
        raise TokenCountingError("The LM Studio SDK fallback requires a direct HTTP server address, "
                                 "not an HTTPS or path-prefixed proxy. Use a chat-token-count endpoint.")
    # The SDK prompt-template RPC has no prediction-config parameter. Do not
    # silently ignore options that can change the formatted prompt.
    formatting_options = {"chat_template", "chat_template_kwargs", "response_format",
                          "reasoning_effort", "enable_thinking", "preset",
                          "system_prompt", "add_generation_prompt", "continue_final_message",
                          "parallel_tool_calls"}
    if formatting_options & profile.request_options.keys() or profile.request_options.get("tool_choice", "auto") != "auto":
        raise TokenCountingError("LM Studio's native template RPC cannot count this request with "
                                 "custom prompt-formatting options. A direct chat-token-count endpoint is required.")
    history = native_history(messages)
    try:
        from lmstudio import AsyncClient
    except ImportError:
        raise TokenCountingError("The lmstudio Python SDK is required for native LM Studio token counting. "
                                 "Install AgileCode's declared dependencies.") from None

    stage = "creating the SDK client"

    async def count():
        nonlocal stage
        # SDK 1.5.0 accepts api_host but not api_token, even when None.
        # Only pass a credential when configured and supported. Never silently
        # drop a configured credential or fall back to an unauthenticated call.
        kwargs = {"api_host": parsed.netloc}
        if api_token:
            if "api_token" not in inspect.signature(AsyncClient).parameters:
                raise TokenCountingError(
                    "The installed LM Studio SDK does not support the configured API token. "
                    "Use an SDK release with authenticated client support.")
            kwargs["api_token"] = api_token
        # Explicit address, no default-server discovery and no model() call:
        # model() can load a model, which token counting must never do.
        client = AsyncClient(**kwargs)
        stage = "connecting to the existing LM Studio server"
        async with client:
            stage = "listing loaded model instances"
            loaded = await client.llm.list_loaded()
            handle = next((item for item in loaded if item.identifier == instance), None)
            if handle is None:
                raise TokenCountingError("The selected LM Studio model instance is no longer loaded. "
                                         "Token counting will not load a model.")
            stage = "applying the loaded model's prompt template"
            formatted = await handle.apply_prompt_template(
                history, opts={"toolDefinitions": list(tools)} if tools else {})
            stage = "counting the formatted prompt tokens"
            result = await handle.count_tokens(formatted)
            if type(result) is not int or result < 0:
                raise TokenCountingError("LM Studio did not return a valid token count.")
            stage = "closing the SDK connection"
        return result

    try:
        async with asyncio.timeout(profile.timeout_seconds):
            return await count()
    except TokenCountingError:
        raise
    except Exception as exc:
        # Identify the failing operation. Only include concise local Python API
        # errors, not arbitrary server response bodies that may echo task data.
        detail = ""
        if isinstance(exc, (TypeError, ValueError, AttributeError)):
            reason = str(exc)
            if api_token:
                reason = reason.replace(api_token, "[REDACTED]")
            detail = ": " + reason[:500]
        raise TokenCountingError(
            f"LM Studio native token counting failed while {stage} "
            f"({type(exc).__name__}{detail}).") from None


class PromptTokenCounter:
    def __init__(self, adapter):
        self.adapter = adapter
        self.modes = {}
        self.mismatches = {}
        self.llamacpp = set()

    def invalidate(self, key):
        self.modes.pop(key, None)
        self.mismatches.pop(key, None)
        self.llamacpp.discard(key)

    async def _post(self, profile, url, body, *, capability_probe=False):
        try:
            response = await self.adapter.http.post(
                url, json=body, headers=self.adapter.headers(profile),
                timeout=profile.timeout_seconds)
        except httpx.TransportError as exc:
            raise TokenCountingError(f"Cannot contact provider token-count API ({type(exc).__name__}).") from None
        if response.status_code in {404, 405, 501}:
            return None
        if not response.is_success:
            # Do not record an echoed prompt or token in provider error text.
            raise TokenCountingError(f"Provider token-count API returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            if capability_probe:
                return None
            raise TokenCountingError("Provider token-count API returned invalid JSON.") from None
        if not isinstance(data, dict):
            if capability_probe:
                return None
            raise TokenCountingError("Provider token-count API returned an invalid response.")
        return data

    async def count(self, profile, messages, tools):
        key = self.adapter._context_key(profile)
        if key in self.mismatches:
            raise TokenCountingError(self.mismatches[key])
        root = self.adapter._provider_root(profile.base_url)
        mode = self.modes.get(key)
        body = request_body(profile, messages, tools)
        if mode is None or mode[0] == "direct":
            data = await self._post(
                profile, profile.base_url.rstrip("/") + "/chat/completions/input_tokens",
                body, capability_probe=True)
            # Some OpenAI-compatible servers return HTTP 200 even for an
            # unsupported route. Status alone does not establish capability.
            # Only a valid count response can select the direct counter.
            value = data.get("input_tokens") if data is not None else None
            if type(value) is int and value >= 0 and not data.get("error"):
                if mode is None:
                    props = await self.adapter._get_json(root + "/props?model=" +
                        quote(profile.model, safe=""), profile)
                    if props and self.adapter._context_value(
                            (props.get("default_generation_settings") or {}).get("n_ctx")) is not None:
                        self.llamacpp.add(key)
                self.modes[key] = ("direct", None)
                return value
            self.modes.pop(key, None)
            mode = None

        if mode is None:
            data = await self.adapter._get_json(root + "/api/v1/models", profile)
            instance = native_instance(data, profile.model)
            if instance is not None:
                mode = ("lmstudio", instance)
            else:
                mode = ("llamacpp", None)
            self.modes[key] = mode

        if mode[0] == "lmstudio":
            headers = self.adapter.headers(profile)
            return await lmstudio_count(profile, mode[1], messages, tools,
                                        api_token=headers.get("Authorization", "")[7:] or None)

        # Older llama.cpp: apply the same server chat template, then count the
        # resulting token IDs with the same add_special/parse_special flags as
        # its chat-completion path. This is exact for text-only requests.
        if not text_only(messages):
            raise TokenCountingError("An exact multimodal token-count endpoint is required for this request.")
        formatted = await self._post(profile, root + "/apply-template", body)
        if formatted is None or not isinstance(formatted.get("prompt"), str):
            raise TokenCountingError("Provider has no supported exact chat-token-count API. "
                                     "Use LM Studio or llama.cpp with token-count support.")
        tokens = await self._post(profile, root + "/tokenize", {
            "model": profile.model, "content": formatted["prompt"],
            "add_special": True, "parse_special": True})
        if tokens is None or not isinstance(tokens.get("tokens"), list) or any(
                type(token) is not int for token in tokens["tokens"]):
            raise TokenCountingError("Provider did not return actual token IDs from /tokenize.")
        self.llamacpp.add(key)
        return len(tokens["tokens"])

    def verify(self, profile, expected, usage):
        if type(expected) is not int or not isinstance(usage, dict):
            return None
        reported = usage.get("prompt_tokens")
        if type(reported) is not int or reported < 0:
            return None
        if expected == reported:
            return None
        message = (f"Provider reported {reported} prompt tokens but its preflight counter returned {expected}. "
                   "Exact context accounting is unavailable for this model/request format. "
                   "Reload/reconfigure the provider or use a direct chat-token-count endpoint; no estimates are used.")
        self.mismatches[self.adapter._context_key(profile)] = message
        return message
