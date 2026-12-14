import io
import json

import pytest

import handler

EVENT = {
    "id": "c4c1c1c9-6542-e61b-6ef0-8c4d36933a92",
    "detail-type": "CloudWatch Alarm State Change",
    "source": "aws.cloudwatch",
    "account": "123456789012",
    "region": "us-east-1",
    "detail": {
        "alarmName": "demo-service-disk-utilization-high",
        "state": {"value": "ALARM"},
        "configuration": {
            "description": "disk > 90%",
            "metrics": [{"id": "m1", "metricStat": {"metric": {
                "namespace": "CWAgent", "name": "disk_used_percent",
                "dimensions": {"InstanceId": "i-0abc", "path": "/", "device": "nvme0n1p1", "fstype": "xfs"},
            }, "period": 300, "stat": "Average"}}],
        },
    },
}


def test_normalizes_cwagent_disk_alarm():
    p = handler._normalize_event(EVENT)
    assert p["resource_type"] == "ec2_instance"
    assert p["resource_id"] == "i-0abc"
    assert p["metric_name"] == "disk_used_percent"
    assert p["event_id"] == EVENT["id"]


def test_normalizes_list_dimensions_and_unknown_namespace():
    ev = json.loads(json.dumps(EVENT))
    ev["detail"]["configuration"]["metrics"][0]["metricStat"]["metric"] = {
        "namespace": "AWS/EBS", "name": "BurstBalance", "dimensions": [{"name": "VolumeId", "value": "vol-1"}]}
    assert handler._normalize_event(ev)["resource_id"] == "vol-1"
    ev["detail"]["configuration"]["metrics"][0]["metricStat"]["metric"]["namespace"] = "Custom/X"
    assert handler._normalize_event(ev)["resource_type"] == "other"


def test_session_id_is_deterministic_and_long_enough():
    sid = handler.session_id_for(EVENT)
    assert sid == handler.session_id_for(EVENT) and len(sid) >= 33
    assert len(handler.session_id_for({})) >= 33


class FakeAgentCore:
    def __init__(self):
        self.calls = []

    def invoke_agent_runtime(self, **kwargs):
        self.calls.append(kwargs)
        return {"response": io.BytesIO(b'{"status": "accepted"}')}


@pytest.fixture
def fake_client(monkeypatch):
    fake = FakeAgentCore()
    monkeypatch.setattr(handler, "_agentcore", fake)
    monkeypatch.setenv("AGENT_RUNTIME_ARN", "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/x")
    return fake


def test_handler_invokes_runtime(fake_client):
    out = handler.handler(EVENT, None)
    assert json.loads(out["body"]) == {"status": "accepted"}
    call = fake_client.calls[0]
    assert call["runtimeSessionId"] == handler.session_id_for(EVENT)
    assert json.loads(call["payload"])["resource_id"] == "i-0abc"


def test_handler_ignores_ok_state(fake_client):
    ev = json.loads(json.dumps(EVENT))
    ev["detail"]["state"]["value"] = "OK"
    assert "ignored" in handler.handler(ev, None)["body"]
    assert fake_client.calls == []
