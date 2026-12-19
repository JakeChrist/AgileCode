import pytest

from test_tool_settings_qml import QObject, invoke, main, provider, qt, value, wait_for


@pytest.mark.parametrize("index, expected", [(2, "two"), (0, None)])
def test_edit_provider_on_in_progress_ticket(main, index, expected):
    root, backend = main
    root.setProperty("providerPool", {"default_provider_id": "one",
                                     "providers": [provider("one"), provider("two")]})
    root.setProperty("selectedTicket", "active")
    root.setProperty("detail", {"ticket": {"id": "active", "state": "In Progress", "revision": 4,
                                            "provider_id": "one", "title": "Active ticket"}})
    dialog = root.findChild(QObject, "editTicketDialog")
    invoke(dialog, "open")
    chooser = root.findChild(QObject, "editProvider")
    wait_for(lambda: value(chooser, "enabled"))
    chooser.setProperty("currentIndex", index)
    invoke(dialog, "accept")
    payload = next(data for action, data in backend.calls if action == "edit_ticket")
    assert payload["provider_id"] == expected
    assert "description" not in payload
