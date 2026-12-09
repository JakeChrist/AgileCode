from agilecode.adapters.generation_rate import GenerationRate, combined_generation_rate


def test_estimated_rate_counts_bytes_not_chunks_or_prompt_and_expires():
    meter = GenerationRate()
    meter.observe({}, [], now=0)  # prompt/setup/role event
    meter.observe({}, [("text", "abc")], now=100)
    assert combined_generation_rate([meter], now=100.5)["tokens_per_second"] is None
    meter.observe({}, [("reasoning", "abcdef"), ("tool_delta", {
        "id": "not-model-output", "function": {"arguments": "123456"},
    })], now=101)
    assert combined_generation_rate([meter], now=101) == {"tokens_per_second": 4, "estimated": True}
    assert combined_generation_rate([meter], now=104)["tokens_per_second"] is None


def test_reported_counts_and_concurrent_estimates():
    exact, approximate = GenerationRate(), GenerationRate()
    for time, count in [(10, 2), (11, 12)]:
        exact.observe({"usage": {"completion_tokens": count}}, [("text", "abc")], now=time)
        approximate.observe({}, [("text", "abcdef")], now=time)
    assert combined_generation_rate([exact], now=11) == {"tokens_per_second": 10, "estimated": False}
    assert combined_generation_rate([exact, approximate], now=11) == {"tokens_per_second": 12, "estimated": True}
    assert combined_generation_rate([], now=11) == {"tokens_per_second": None, "estimated": False}
    exact.observe({}, [("text", "abc")], now=12)
    assert combined_generation_rate([exact], now=12) == {"tokens_per_second": 1, "estimated": True}


def test_rolling_window_and_provider_counter_reset():
    meter = GenerationRate()
    for time, count in [(0, 1), (1, 101), (2, 111), (3, 121), (4, 131)]:
        meter.observe({"timings": {"predicted_n": count}}, [], now=time)
    assert combined_generation_rate([meter], now=4) == {"tokens_per_second": 10, "estimated": False}
    meter.observe({"timings": {"predicted_n": 1}}, [], now=5)
    assert combined_generation_rate([meter], now=5)["tokens_per_second"] is None
    meter.observe({"timings": {"predicted_n": 6}}, [], now=6)
    assert combined_generation_rate([meter], now=6) == {"tokens_per_second": 5, "estimated": False}
