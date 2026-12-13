"""Throughput from actual provider token counters or generation timings."""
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
        self._started = monotonic()
        self._final_provider_rate = None

    def observe(self, chunk, events, *, now=None):
        now = monotonic() if now is None else now
        for source, field in (("timings", "predicted_per_second"), ("stats", "tokens_per_second")):
            data = chunk.get(source)
            speed = data.get(field) if isinstance(data, dict) else None
            if type(speed) in (int, float) and isfinite(speed) and speed > 0:
                self._timing = (now, float(speed))
                if any(choice.get("finish_reason") for choice in chunk.get("choices", [])) or chunk.get("usage"):
                    self._final_provider_rate = float(speed)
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

    def completed(self, usage, *, now=None):
        """Retain completed-request usage and a separately identified rate.

        The ordinary OpenAI-compatible API may send actual token counts only
        in the final chunk. If it supplies no generation timing, measure the
        whole request's elapsed time, including prompt processing. Do not
        describe that wall-clock rate as the provider's decode speed.
        """
        now = monotonic() if now is None else now
        usage = usage if isinstance(usage, dict) else {}
        count = usage.get("completion_tokens")
        if type(count) is not int or count < 0:
            count = None
        total = usage.get("total_tokens")
        if type(total) is not int or total < 0:
            prompt = usage.get("prompt_tokens")
            total = prompt + count if type(prompt) is int and prompt >= 0 and count is not None else None
        speed = self._final_provider_rate
        source = "provider" if speed is not None else None
        elapsed = now - self._started
        if speed is None and count is not None and elapsed > 0:
            speed = count / elapsed
            source = "request"
        if count is None and total is None and speed is None:
            return None
        return {"completion_tokens": count, "total_tokens": total,
                "tokens_per_second": speed, "source": source}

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
