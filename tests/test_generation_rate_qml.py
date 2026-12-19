"""Exercise the live throughput label using the real QML response boundary."""
import json

from test_tool_settings_qml import QQuickItem, QTest, main, qt, value, wait_for


def test_generation_rate_label_is_live_and_reports_unavailable(main):
    root, backend = main
    label = root.findChild(QQuickItem, "generationRateLabel")
    assert label is not None
    assert not value(label, "visible")

    def update(rate, active):
        identity = "rate-test"
        root.setProperty("generationRateRequestId", identity)
        backend.response.emit(identity, "generation_rate", json.dumps({
            "ok": True, "data": {"tokens_per_second": rate, "active": active},
        }))

    update(107.34, 1)
    wait_for(lambda: value(label, "visible"))
    assert value(label, "text") == "Total: 107.3 tok/s"
    update(None, 1)
    wait_for(lambda: value(label, "text") == "Token rate unavailable")
    update(None, 0)
    wait_for(lambda: not value(label, "visible"))


def test_pending_rate_poll_does_not_hide_active_generation(main):
    root, backend = main
    label = root.findChild(QQuickItem, "generationRateLabel")
    root.setProperty("engineReady", True)

    def reply(rate, active):
        identity = value(root, "generationRateRequestId")
        backend.response.emit(identity, "generation_rate", json.dumps({
            "ok": True, "data": {"tokens_per_second": rate, "active": active},
        }))

    wait_for(lambda: value(root, "generationRateRequestId"), 2000)
    reply(125.0, 1)
    wait_for(lambda: value(root, "generationRateRequestId"), 2000)
    pending = value(root, "generationRateRequestId")
    QTest.qWait(1200)  # Let the next timer tick pass with a reply in flight.
    assert value(root, "generationRateRequestId") == pending
    assert value(label, "visible")
    assert value(label, "text") == "Total: 125.0 tok/s"
    reply(None, 0)
    wait_for(lambda: not value(label, "visible"))
