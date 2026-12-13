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
    assert combined_generation_rate([exact], now=12) == {"tokens_per_second": None, "active": 1}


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
