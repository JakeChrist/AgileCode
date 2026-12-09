"""Transient, local measurements of streamed completion throughput."""
from collections import deque
import json
from time import monotonic


_WINDOW = 3.0


def _trim(samples, now):
    # Keep the observation just before the window as a baseline.
    while len(samples) > 1 and samples[1][0] <= now - _WINDOW:
        samples.popleft()


def _append(samples, now, count):
    if samples and (now - samples[-1][0] >= _WINDOW or count < samples[-1][1]):
        samples.clear()
    if not samples or count != samples[-1][1]:
        samples.append((now, count))
    _trim(samples, now)


def _rate(samples, now):
    _trim(samples, now)
    if len(samples) < 2 or now - samples[-1][0] >= _WINDOW:
        return None
    elapsed = now - samples[0][0]
    if elapsed < 0.25 or samples[-1][0] <= samples[0][0]:
        return None
    return (samples[-1][1] - samples[0][1]) / elapsed


def _output_bytes(events):
    total = 0
    for kind, value in events:
        if kind in {"text", "reasoning"}:
            total += len(value.encode("utf-8", errors="replace"))
        elif kind == "tool_delta":
            function = value.get("function") or {}
            for field in ("name", "arguments"):
                fragment = function.get(field)
                if fragment:
                    if not isinstance(fragment, str):
                        fragment = json.dumps(fragment)
                    total += len(fragment.encode("utf-8", errors="replace"))
    return total


class GenerationRate:
    """Per-request rolling counter; no prompt bytes or setup time are counted."""
    def __init__(self):
        self._bytes = 0
        self._output = deque()
        self._reported = deque()
        self._source = None

    def observe(self, chunk, events, *, now=None):
        now = monotonic() if now is None else now
        size = _output_bytes(events)
        if size:
            self._bytes += size
            _append(self._output, now, self._bytes)
        # Standard usage may arrive only in the final event. Some compatible
        # providers also report cumulative generation timings on live chunks.
        for source, field in (("usage", "completion_tokens"), ("timings", "predicted_n")):
            data = chunk.get(source)
            count = data.get(field) if isinstance(data, dict) else None
            if type(count) is int and count > 0:
                if source != self._source:
                    self._reported.clear()
                    self._source = source
                _append(self._reported, now, count)
                break

    def sample(self, now):
        reported = _rate(self._reported, now)
        if reported is not None and (not self._output or self._reported[-1][0] >= self._output[-1][0]):
            return reported, False
        estimated = _rate(self._output, now)
        # Same UTF-8 bytes/3 approximation as the context budget estimator;
        # clearly labelled as approximate in the UI, never one token per chunk.
        return (estimated / 3, True) if estimated is not None else None


def combined_generation_rate(rates, *, now=None):
    now = monotonic() if now is None else now
    samples = [sample for rate in rates if (sample := rate.sample(now)) is not None]
    return {"tokens_per_second": sum(rate for rate, _ in samples) if samples else None,
            "estimated": any(estimated for _, estimated in samples)}
