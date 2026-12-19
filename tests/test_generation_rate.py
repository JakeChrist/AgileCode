from agilecode.adapters.generation_rate import GenerationRate, combined_generation_rate


def test_streamed_text_without_provider_counters_is_never_a_measurement():
    meter = GenerationRate()
    meter.observe({}, [("text", "abc")], now=100)
    meter.observe({}, [("reasoning", "abcdef"), ("tool_delta", {"function": {"arguments": "123456"}})], now=101)
    assert combined_generation_rate([meter], now=101) == {"tokens_per_second": None, "active": 1}


def test_reported_counts_and_incomplete_concurrent_total():
    exact, unknown = GenerationRate(), GenerationRate()
    for time, count in [(10, 2), (11, 12)]:
        exact.observe({"usage": {"completion_tokens": count}}, [("text", "abc")], now=time)
        unknown.observe({}, [("text", "abcdef")], now=time)
    assert combined_generation_rate([exact], now=11) == {"tokens_per_second": 10, "active": 1}
    assert combined_generation_rate([exact, unknown], now=11) == {"tokens_per_second": None, "active": 2}
    assert combined_generation_rate([], now=11) == {"tokens_per_second": None, "active": 0}
    exact.observe({}, [("text", "abc")], now=12)
    assert combined_generation_rate([exact], now=12) == {"tokens_per_second": 10, "active": 1}
    assert combined_generation_rate([exact], now=14) == {"tokens_per_second": None, "active": 1}


def test_rolling_window_and_provider_counter_reset():
    meter = GenerationRate()
    for time, count in [(0, 1), (1, 101), (2, 111), (3, 121), (4, 131)]:
        meter.observe({"timings": {"predicted_n": count}}, [], now=time)
    assert combined_generation_rate([meter], now=4) == {"tokens_per_second": 10, "active": 1}
    meter.observe({"timings": {"predicted_n": 1}}, [], now=5)
    assert combined_generation_rate([meter], now=5)["tokens_per_second"] is None
    meter.observe({"timings": {"predicted_n": 6}}, [], now=6)
    assert combined_generation_rate([meter], now=6)["tokens_per_second"] == 5


def test_provider_generation_speed_and_expiration():
    first, second = GenerationRate(), GenerationRate()
    first.observe({"timings": {"predicted_per_second": 85.5}}, [], now=1)
    second.observe({"stats": {"tokens_per_second": 42.0}}, [], now=1)
    assert combined_generation_rate([first, second], now=2) == {"tokens_per_second": 127.5, "active": 2}
    assert combined_generation_rate([first, second], now=4)["tokens_per_second"] is None



def test_final_usage_alone_does_not_measure_decode_speed():
    meter = GenerationRate()
    meter.observe({}, [("text", "First chunk")], now=100)
    meter.observe({}, [("reasoning", "More output")], now=102)
    meter.observe({"choices": [], "usage": {"completion_tokens": 80, "prompt_tokens": 1200,
                                            "total_tokens": 1280}}, [], now=103)
    assert meter.sample(103) is None


def test_sparse_stats_survive_output_but_ignore_prompt_processing_and_expire():
    decoding, waiting = GenerationRate(), GenerationRate()
    waiting.observe({"usage": {"prompt_tokens": 60000, "completion_tokens": 0}}, [], now=1)
    decoding.observe({"usage": {"completion_tokens": 4}}, [], now=30)
    decoding.observe({}, [("reasoning", "fragment")], now=30.5)
    decoding.observe({"usage": {"completion_tokens": 104}}, [], now=31)
    assert combined_generation_rate([decoding, waiting], now=31) == {"active": 1, "tokens_per_second": 100}
    decoding.observe({"stats": {"tokens_per_second": 97.5}}, [], now=32)
    decoding.observe({}, [("tool_delta", {})], now=34)
    assert decoding.sample(34) == 97.5
    assert decoding.sample(35) is None


def test_concurrent_models_request_timings_together_and_never_double_count():
    class Timings:
        def __init__(self):
            self.calls = []
            self.speed = None

        def sample(self, count):
            self.calls.append(count)
            return self.speed

    a, b = Timings(), Timings()
    meters = [GenerationRate(timings=t) for t in (a, a, b)]
    for meter in meters:
        meter.observe({}, [("text", "output")], now=1)
    meters[0].observe({"stats": {"tokens_per_second": 12}}, [], now=1)
    assert combined_generation_rate(meters, now=1) == {"active": 3, "tokens_per_second": None}
    assert a.calls == [2] and b.calls == [1]
    a.speed, b.speed = 37, 44
    assert combined_generation_rate(meters, now=1) == {"active": 3, "tokens_per_second": 81}
    meters[1].observe({"stats": {"tokens_per_second": 14}}, [], now=2)
    assert combined_generation_rate(meters, now=2) == {"active": 3, "tokens_per_second": 70}
    assert a.calls == [2, 2]
