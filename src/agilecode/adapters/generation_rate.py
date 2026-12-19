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
    if elapsed < 0.25:
        return None
    return (samples[-1][1] - samples[0][1]) / elapsed


class GenerationRate:
    """Measure only actual generated tokens; never infer tokens from text."""

    def __init__(self, *, timings=None):
        self.timings = timings
        self._reported = deque()
        self._source = None
        self._timing = None
        self.generating = False

    def observe(self, chunk, events, *, now=None):
        now = monotonic() if now is None else now
        if events:
            self.generating = True
        for source, field in (("usage", "completion_tokens"), ("timings", "predicted_n")):
            data = chunk.get(source)
            count = data.get(field) if isinstance(data, dict) else None
            if type(count) is int and count > 0:
                self.generating = True
                if source != self._source:
                    self._reported.clear()
                    self._source = source
                if self._reported and count < self._reported[-1][1]:
                    self._timing = None
                _append(self._reported, now, count)
                break

        for source, field in (("timings", "predicted_per_second"), ("stats", "tokens_per_second")):
            data = chunk.get(source)
            speed = data.get(field) if isinstance(data, dict) else None
            if type(speed) in (int, float) and isfinite(speed) and speed > 0:
                self.generating = True
                self._timing = (now, float(speed))
                break

    def sample(self, now):
        # Text, reasoning and tool fragments can arrive between provider
        # measurements. They neither invalidate a sample nor extend its life.
        if self._timing is not None and now - self._timing[0] < _WINDOW:
            return self._timing[1]
        return _rate(self._reported, now)


def combined_generation_rate(rates, *, now=None):
    now = monotonic() if now is None else now
    # A request still waiting for its first output has no decode rate yet.
    groups = {}
    for rate in rates:
        if rate.generating:
            groups.setdefault(rate.timings, []).append(rate.sample(now))
    active = sum(map(len, groups.values()))
    totals = []
    for timings, samples in groups.items():
        if None in samples:
            # Replace the whole model group, so no stream is counted twice.
            # Poll every group even if another is waiting for its first sample.
            totals.append(timings.sample(len(samples)) if timings is not None else None)
        else:
            totals.append(sum(samples))
    return {"tokens_per_second": sum(totals) if totals and None not in totals else None,
            "active": active}
