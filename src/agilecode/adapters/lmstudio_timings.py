"""Live llama.cpp decode timings from LM Studio's diagnostics WebSocket."""
import asyncio
import json
import logging
import math
import os
import re
import secrets
from time import monotonic

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException


# LM Studio forwards llama.cpp's per-slot timing reports about every 3 seconds.
# Keep a little margin for scheduling jitter. Never parse prompt or total time.
_SLOT = re.compile(
    r"\bslot\s+(print_timing|release):\s*id\s+(\d+)\s*\|\s*task\s+(\d+)\s*\|\s*(.*)"
)
_DECODE = re.compile(r"n_(?:gen|decoded)\s*=\s*\d+\s*,.*?\btg_3s\s*=\s*(\d+(?:\.\d+)?)\s*t/s\b")


class _DirectConnection(connect):
    def process_redirect(self, exc):
        # Keep the diagnostics handshake on the configured model server.
        return exc


class LMStudioTimings:
    """One subscription shared by concurrent requests for a loaded model."""

    def __init__(self, root, model, api_key_env):
        self.url = "ws" + root.removeprefix("http") + "/diagnostics"
        self.model = model
        self.api_key_env = api_key_env
        self._slots = {}
        self._task = None

    def _observe(self, data):
        if data.get("type") != "runtime.log" or data.get("modelIdentifier") != self.model:
            return
        for line in data.get("message", "").splitlines():
            match = _SLOT.search(line)
            if not match:
                continue
            kind, slot, task, body = match.groups()
            key = (data.get("pid"), slot)
            if kind == "release":
                if key in self._slots and self._slots[key][0] == task:
                    del self._slots[key]
            elif timing := _DECODE.match(body):
                speed = float(timing[1])
                if math.isfinite(speed) and speed > 0:
                    self._slots[key] = (task, monotonic(), speed)

    async def _listen(self):
        # Same handshake as LM Studio's native client. Never read ambient keys.
        if self.api_key_env:
            token = os.getenv(self.api_key_env, "")
            match = re.fullmatch(r"sk-lm-([a-zA-Z0-9]{8}):([a-zA-Z0-9]{20})", token)
            if not match:
                return
            identity, passkey = match.groups()
        else:
            identity, passkey = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
        try:
            # The channel also carries unrelated events. Don't trace frames or
            # retain inputs, outputs or the event history.
            async with _DirectConnection(
                self.url, proxy=None, open_timeout=3, close_timeout=0.2,
                logger=logging.Logger("agilecode.timings", level=logging.CRITICAL),
            ) as socket:
                await socket.send(json.dumps({"authVersion": 1, "clientIdentifier": identity,
                                              "clientPasskey": passkey}))
                if json.loads(await asyncio.wait_for(socket.recv(), 3)).get("success") is not True:
                    return
                await socket.send(json.dumps({"type": "channelCreate", "channelId": 1,
                                              "endpoint": "streamLogs"}))
                async for raw in socket:
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8")
                    if "runtime.log" not in raw:
                        continue
                    packet = json.loads(raw)
                    if packet.get("type") == "channelSend" and packet.get("channelId") == 1:
                        self._observe(packet["message"]["log"]["data"])
        except (OSError, WebSocketException, ValueError, TypeError, KeyError, AttributeError):
            # Diagnostic capability is optional and must never interrupt inference.
            return
        finally:
            self._slots.clear()

    def sample(self, active):
        if self._task is None:
            self._task = asyncio.create_task(self._listen())
        now = monotonic()
        speeds = [speed for _, at, speed in self._slots.values() if now - at < 4.5]
        # The runtime has slot IDs, but no chat completion IDs. Only use a
        # complete count of slots for this model. Other clients running the
        # same model cannot always be distinguished from this one.
        return sum(speeds) if len(speeds) == active and active else None

    async def close(self):
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
