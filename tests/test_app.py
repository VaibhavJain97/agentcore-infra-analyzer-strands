import time

import pytest
from pydantic import ValidationError

import app as app_module
from conftest import alarm_payload


def test_async_accept_and_dedupe(monkeypatch):
    done = []
    monkeypatch.setattr(app_module, "handle_alarm", lambda p: done.append(p["alarm_name"]) or {"status": "resolved"})
    app_module._seen_event_ids.clear()
    payload = alarm_payload("i-1", alarm_name="a", event_id="evt-1")

    first = app_module.invoke(payload)
    assert first["status"] == "accepted"
    assert app_module.invoke(payload)["status"] == "duplicate_ignored"

    for _ in range(50):
        if done:
            break
        time.sleep(0.02)
    assert done == ["a"]


def test_sync_mode_returns_outcome(monkeypatch):
    monkeypatch.setattr(app_module, "handle_alarm", lambda p: {"status": "triaged_no_action"})
    app_module._seen_event_ids.clear()
    assert app_module.invoke({**alarm_payload("i-1"), "sync": True}) == {"status": "triaged_no_action"}


def test_invalid_payload_is_rejected_up_front():
    with pytest.raises(ValidationError):
        app_module.invoke({"alarm_name": "missing everything else"})
