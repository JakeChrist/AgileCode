"""Provider selection is live, including inside an existing step and after resume."""
import asyncio
import json

import pytest

from agilecode.adapters.model import ModelError, ModelUnavailable, Turn
from agilecode.core.application import Application
from agilecode.core.types import ModelProfile, ProviderConfig, Settings
from conftest import ScriptClient


class ProbeClient(ScriptClient):
    def __init__(self):
        super().__init__()
        self.requests = asyncio.Queue()
        self.replies = asyncio.Queue()
        self.unloaded = set()

    async def resolve(self, profile):
        if profile.model in self.unloaded:
            raise ModelError("Loaded context window unavailable for " + profile.model)
        return profile

    async def context_window(self, profile):
        return 16384 if profile.model == "first" else 32768

    async def stream(self, profile, messages, tools, on_delta):
        self.requests.put_nowait((profile.model, messages))
        reply = await self.replies.get()
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, Turn):
            return reply
        return Turn({"role": "assistant", "content": reply}, profile.model, None, "stop")

    async def next_request(self, expected):
        model, messages = await asyncio.wait_for(self.requests.get(), 8)
        assert model == expected
        return messages


def save(app, identity, model, default=False):
    app.config.save_provider(ProviderConfig(id=identity, name=identity,
        profile=ModelProfile(model=model)), make_default=default)


async def start(app, provider_id=None):
    await app.open(initialize=True)
    await app.config.save(Settings(autonomy="full", merge_on_completion=False))
    save(app, "one", "first", True)
    save(app, "two", "second")
    ticket = await app.create_ticket("Live provider", "Test provider selection.", provider_id=provider_id)
    await app.move_ticket(ticket["id"], "Ready")
    return ticket["id"], await app.start_ticket(ticket["id"])


async def test_current_default_and_live_ticket_override_within_one_step(repository, tmp_path):
    client = ProbeClient()
    app = Application(repository, tmp_path / "global", client=client)
    try:
        ticket_id, run = await start(app)
        assert "provider_id" not in json.loads(run["snapshot"])
        await client.next_request("first")
        app.config.set_default_provider("two")
        client.replies.put_nowait("First response")
        history = await client.next_request("second")
        assert any(m.get("content") == "First response" for m in history)

        ticket = await app.find_ticket(ticket_id)
        await app.edit_ticket(ticket_id, expected_revision=ticket["revision"], provider_id="one")
        client.replies.put_nowait("Second response")
        await client.next_request("first")
        save(app, "one", "new-model")
        client.replies.put_nowait("Third response")
        await client.next_request("new-model")

        ticket = await app.find_ticket(ticket_id)
        await app.edit_ticket(ticket_id, expected_revision=ticket["revision"], provider_id=None)
        client.replies.put_nowait("Fourth response")
        await client.next_request("second")
        attempts = await app.store.query("SELECT * FROM attempts WHERE run_id=?", (run["id"],))
        assert len(attempts) == 1
        rows = await app.store.query("SELECT model,input FROM requests WHERE session_id=? ORDER BY rowid",
                                     (attempts[0]["session_id"],))
        assert [row["model"] for row in rows] == ["first", "second", "first", "new-model", "second"]
        assert [json.loads(row["input"])["budget"]["context_window"] for row in rows[:2]] == [16384, 32768]
    finally:
        await app.close()


@pytest.mark.parametrize("explicit", [True, False])
async def test_resume_existing_attempt_after_relaunch_ignores_saved_model(repository, tmp_path, explicit):
    client = ProbeClient()
    home = tmp_path / "global"
    app = Application(repository, home, client=client)
    try:
        ticket_id, run = await start(app, "one" if explicit else None)
        await client.next_request("first")
        client.replies.put_nowait("Retain this history")
        await client.next_request("first")
        client.replies.put_nowait(ModelError("Interrupted"))
        assert (await asyncio.wait_for(app.wait_for_run(run["id"]), 8))["state"] == "paused"
        original = await app.store.one("SELECT * FROM attempts WHERE run_id=?", (run["id"],))
        # Existing saved runs contain a provider id and may have member overrides.
        snapshot = json.loads(run["snapshot"])
        snapshot.update(provider_id="one", ticket_provider_id="one" if explicit else None)
        for member in snapshot["team"]["members"]:
            member["model_override"] = "one"
        await app.store.update("runs", run["id"], snapshot=json.dumps(snapshot))
        app.config.set_default_provider("two")
        if explicit:
            save(app, "one", "reloaded")
        else:
            app.config.delete_provider("one")
    finally:
        await app.close()

    client = ProbeClient()
    client.unloaded.add("first")
    app = Application(repository, home, client=client)
    await app.open()
    try:
        await app.resume_run(ticket_id)
        history = await client.next_request("reloaded" if explicit else "second")
        assert any(m.get("content") == "Retain this history" for m in history)
        attempts = await app.store.query("SELECT * FROM attempts WHERE run_id=?", (run["id"],))
        assert len(attempts) == 1
        assert attempts[0]["session_id"] == original["session_id"]
        assert attempts[0]["id"] == original["id"]

        # A subsequent step must also ignore the old run and member defaults.
        client.replies.put_nowait(Turn({"role": "assistant", "content": None, "tool_calls": [{
            "id": "done", "type": "function", "function": {"name": "finish_step",
            "arguments": json.dumps({"status": "PASS", "summary": "Done", "output": "Ready."})},
        }]}, finish_reason="tool_calls"))
        await client.next_request("reloaded" if explicit else "second")
        steps = await app.store.query("SELECT step_id FROM attempts WHERE run_id=?", (run["id"],))
        assert len({step["step_id"] for step in steps}) == 2
    finally:
        await app.close()


async def test_switch_model_during_transport_retry(repository, tmp_path):
    client = ProbeClient()
    app = Application(repository, tmp_path / "global", client=client)
    try:
        await start(app)
        await client.next_request("first")
        app.config.set_default_provider("two")
        client.replies.put_nowait(ModelUnavailable("Disconnected"))
        await client.next_request("second")
    finally:
        await app.close()


async def test_resume_when_old_model_failed_before_first_request(repository, tmp_path):
    client = ProbeClient()
    client.unloaded.add("first")
    app = Application(repository, tmp_path / "global", client=client)
    try:
        ticket_id, run = await start(app)
        paused = await asyncio.wait_for(app.wait_for_run(run["id"]), 8)
        assert paused["state"] == "paused" and "context window" in paused["error"]
        assert client.requests.empty()
        save(app, "one", "now-loaded", True)
        await app.resume_run(ticket_id)
        await client.next_request("now-loaded")
        attempts = await app.store.query("SELECT model FROM attempts WHERE run_id=?", (run["id"],))
        assert [json.loads(row["model"])["model"] for row in attempts] == ["now-loaded"]
    finally:
        await app.close()
