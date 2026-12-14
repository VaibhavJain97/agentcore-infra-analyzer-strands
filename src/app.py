"""
AgentCore Runtime entrypoint. This is what the Docker image's CMD runs.

A full pipeline run (triage -> remediation -> PR) takes minutes, far longer
than the trigger Lambda should wait. So by default the entrypoint accepts the
alarm, starts the pipeline in a background thread registered as an AgentCore
async task (the runtime reports HealthyBusy and keeps the session alive until
it finishes), and returns {"status": "accepted"} straight away.

Send {"sync": true} in the payload to wait for the result instead - handy for
the local Docker smoke test.

The final CaseOutcome is logged as one line starting with "CASE_OUTCOME " so
it's easy to find in CloudWatch Logs (the live E2E script searches for it).
"""
import json
import logging
import threading

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from agents.sre_orchestrator import handle_alarm
from schemas import AlarmPayload

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("sre-orchestrator")

app = BedrockAgentCoreApp()

# Event ids already accepted by this runtime session. The trigger Lambda uses the
# EventBridge event id as the session id, so retries of the same event land on
# the same session and are ignored here instead of opening a second PR.
_seen_event_ids: set[str] = set()
_seen_lock = threading.Lock()


def _already_seen(event_id: str | None) -> bool:
    if not event_id:
        return False
    with _seen_lock:
        if event_id in _seen_event_ids:
            return True
        _seen_event_ids.add(event_id)
        return False


def _run_case(payload: dict) -> dict:
    alarm_name = payload.get("alarm_name")
    try:
        outcome = handle_alarm(payload)
        logger.info("CASE_OUTCOME %s", json.dumps({"alarm_name": alarm_name, "event_id": payload.get("event_id"), **outcome}))
        return outcome
    except Exception:
        logger.exception("CASE_FAILED alarm_name=%s event_id=%s", alarm_name, payload.get("event_id"))
        raise


def _run_in_background(payload: dict, task_id: int) -> None:
    try:
        _run_case(payload)
    except Exception:
        pass  # already logged in _run_case
    finally:
        app.complete_async_task(task_id)


@app.entrypoint
def invoke(payload: dict) -> dict:
    payload = dict(payload)
    sync = bool(payload.pop("sync", False))
    logger.info("Received alarm payload: %s", json.dumps({k: v for k, v in payload.items() if k != "raw_event"}))

    AlarmPayload.model_validate(payload)  # reject a bad payload now, not later in the background

    if _already_seen(payload.get("event_id")):
        logger.info("Duplicate delivery of event %s ignored", payload["event_id"])
        return {"status": "duplicate_ignored", "event_id": payload["event_id"]}

    if sync:
        return _run_case(payload)

    task_id = app.add_async_task("handle_alarm", {"alarm_name": payload.get("alarm_name")})
    threading.Thread(target=_run_in_background, args=(payload, task_id), daemon=True).start()
    return {"status": "accepted", "alarm_name": payload.get("alarm_name"), "event_id": payload.get("event_id")}


if __name__ == "__main__":
    app.run()
