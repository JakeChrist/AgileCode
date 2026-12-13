"""Provider usage, not a separate tokenizer, drives context decisions."""
from copy import deepcopy

import pytest

from agilecode.adapters.model import ContextWindowChanged, Turn
from agilecode.adapters.store import ProjectStore, decode
from agilecode.core.types import ModelProfile
from agilecode.runtime.conversation import ConversationConfig, ConversationEngine
from agilecode.runtime import conversation_records as records
from agilecode.core.tools import ToolManager
from agilecode.core.types import Events, Settings


class Provider:
    def __init__(self, totals):
        self.totals = iter(totals)
        self.requests = []
        self.summaries = []

    async def context_window(self, profile):
        return 1000

    async def stream(self, profile, messages, tools, on_delta=None):
        if messages[0]["content"].startswith("Summarize the preceding"):
            self.summaries.append(deepcopy(messages))
            return Turn({"role": "assistant", "content": "Earlier findings retained."},
                        profile.model, {"total_tokens": 100}, "stop")
        self.requests.append(deepcopy(messages))
        usage = next(self.totals)
        if usage == "overflow":
            raise ContextWindowChanged("Provider rejected oversized context")
        return Turn({"role": "assistant", "content": "Response"}, profile.model,
                    {"total_tokens": usage} if usage is not None else None, "stop")


@pytest.mark.asyncio
@pytest.mark.parametrize("first_usage, expected", [(899, False), (900, True), (None, False)])
async def test_next_request_compacts_only_after_measured_high_usage(tmp_path, first_usage, expected):
    store = ProjectStore(tmp_path / "project.db")
    await store.open()
    try:
        session = "conversation"
        for message in [{"role": "system", "content": "Pinned"},
                        {"role": "user", "content": "Old observations " * 200},
                        {"role": "user", "content": "Current question"}]:
            await store.message(session, message)
        provider = Provider([first_usage, 500])
        manager = ToolManager([], [], store=store, events=Events(),
                              settings=lambda: Settings(), session_id=session)
        cfg = ConversationConfig(session, profile=lambda: ModelProfile(model="fixture"),
                                 tools=lambda: manager)
        engine = ConversationEngine(store, provider)
        await engine.run_turn(cfg)
        assert not provider.summaries
        receipt = await engine.accept_input(cfg, "New question")
        await engine.run_turn(cfg, receipt)
        assert bool(provider.summaries) is expected
        assert provider.requests[-1][-1]["content"] == "New question"
        if expected:
            assert await records.retained_context(store, session) is not None
        rows = await store.query("SELECT * FROM requests WHERE status='completed' ORDER BY created,rowid")
        assert decode(rows[-1]["usage"]) == {"total_tokens": 500}
        assert decode(rows[-1]["input"])["budget"]["last_total_tokens"] == first_usage
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_provider_overflow_compacts_then_retries_without_a_tokenizer(tmp_path):
    store = ProjectStore(tmp_path / "project.db")
    await store.open()
    try:
        session = "conversation"
        original = [{"role": "system", "content": "Pinned"},
                    {"role": "user", "content": "Old observations " * 200},
                    {"role": "user", "content": "Current question"}]
        for message in original:
            await store.message(session, message)
        provider = Provider(["overflow", 200])
        manager = ToolManager([], [], store=store, events=Events(),
                              settings=lambda: Settings(), session_id=session)
        cfg = ConversationConfig(session, profile=lambda: ModelProfile(model="fixture"),
                                 tools=lambda: manager)
        result = await ConversationEngine(store, provider).run_turn(cfg)
        assert result["status"] == "completed"
        assert provider.requests[0] == original
        assert len(provider.summaries) == 1
        assert provider.requests[-1][-1] == original[-1]
        assert [row["body"] for row in await store.messages(session)][:len(original)] == original
    finally:
        await store.close()
