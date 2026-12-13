"""Exercise the live throughput label using the real QML response boundary."""
import json

from test_tool_settings_qml import QQuickItem, main, qt, value, wait_for


def test_generation_rate_label_is_live_and_reports_unavailable(main):
    root, backend = main
    label = root.findChild(QQuickItem, "generationRateLabel")
    assert label is not None
    assert not value(label, "visible")

    def update(rate, active, last=None):
        identity = "rate-test"
        root.setProperty("generationRateRequestId", identity)
        backend.response.emit(identity, "generation_rate", json.dumps({
            "ok": True, "data": {"tokens_per_second": rate, "active": active, "last": last},
        }))

    update(107.34, 1)
    wait_for(lambda: value(label, "visible"))
    assert value(label, "text") == "Total: 107.3 tok/s"
    update(None, 1)
    wait_for(lambda: value(label, "text") == "Waiting for token usage")
    last = {"tokens_per_second": 80.0, "source": "request",
            "completion_tokens": 160, "total_tokens": 5000}
    update(None, 1, last)
    wait_for(lambda: value(label, "text") == "Last request: 80.0 tok/s (incl. prompt)\nLast output: 160 tokens\nLast total: 5000 tokens")
    update(None, 0, last)
    wait_for(lambda: value(label, "visible"))
    update(107.34, 1, last)
    wait_for(lambda: value(label, "text") == "Total: 107.3 tok/s")
    update(None, 0)
    wait_for(lambda: not value(label, "visible"))
