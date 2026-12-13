"""Live throughput from actual provider token counters or generation timings."""
from collections import deque
from math import isfinite
from time import monotonic


_WINDOW = 3.0


def _trim(samples, now):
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
    elapsed = samples[-1][0] - samples[0][0]
    if now - samples[0][0] < 0.25 or elapsed <= 0:
        return None
    return (samples[-1][1] - samples[0][1]) / elapsed


class GenerationRate:
    """Measure only actual generated tokens; never infer tokens from text."""

    def __init__(self):
        self._reported = deque()
        self._source = None
        self._timing = None

    def observe(self, chunk, events, *, now=None):
        now = monotonic() if now is None else now
        for source, field in (("timings", "predicted_per_second"), ("stats", "tokens_per_second")):
            data = chunk.get(source)
            speed = data.get(field) if isinstance(data, dict) else None
            if type(speed) in (int, float) and isfinite(speed) and speed > 0:
                self._timing = (now, float(speed))
                return

        for source, field in (("usage", "completion_tokens"), ("timings", "predicted_n")):
            data = chunk.get(source)
            count = data.get(field) if isinstance(data, dict) else None
            if type(count) is int and count > 0:
                self._timing = None
                if source != self._source:
                    self._reported.clear()
                    self._source = source
                _append(self._reported, now, count)
                return

        # If generated output is arriving without the corresponding token
        # counters, an older measurement no longer covers the current stream.
        if any(kind in {"text", "reasoning", "tool_delta"} for kind, _ in events):
            self._reported.clear()
            self._timing = None

    def sample(self, now):
        if self._timing is not None and now - self._timing[0] < _WINDOW:
            return self._timing[1]
        return _rate(self._reported, now)


def combined_generation_rate(rates, *, now=None):
    now = monotonic() if now is None else now
    samples = [rate.sample(now) for rate in rates]
    # An incomplete sum is not a total. No estimate or partial sum is shown.
    return {"tokens_per_second": sum(samples) if samples and all(x is not None for x in samples) else None,
            "active": len(samples)}
