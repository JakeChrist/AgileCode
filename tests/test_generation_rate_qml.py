"""Exercise the live throughput label using the real QML response boundary."""
import json

from test_tool_settings_qml import QQuickItem, main, qt, value, wait_for


def test_generation_rate_label_is_live_and_marks_estimates(main):
    root, backend = main
    label = root.findChild(QQuickItem, "generationRateLabel")
    assert label is not None
    assert not value(label, "visible")

    def update(rate, estimated):
        identity = "rate-test"
        root.setProperty("generationRateRequestId", identity)
        backend.response.emit(identity, "generation_rate", json.dumps({
            "ok": True, "data": {"tokens_per_second": rate, "estimated": estimated},
        }))

    update(107.34, False)
    wait_for(lambda: value(label, "visible"))
    assert value(label, "text") == "Total: 107.3 tok/s"
    update(82.5, True)
    wait_for(lambda: value(label, "text") == "Total: ~82.5 tok/s")
    update(None, False)
    wait_for(lambda: not value(label, "visible"))
