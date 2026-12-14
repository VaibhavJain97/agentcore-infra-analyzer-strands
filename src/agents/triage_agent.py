"""
Triage / root-cause analysis specialist ("AWS DevOps" agent).

Wrapped as a single @tool (`run_triage`) so the SRE orchestrator can call it
like any other tool in the agents-as-tools pattern - the orchestrator never
sees this agent's internal reasoning or tool calls, only its final structured
result.

Investigation is entirely LLM-driven: `aws_read` is a generic read-only boto3
caller, not a "find the root cause" API - the model decides which AWS read APIs to
call (CloudWatch alarm history, metric statistics, EC2/EBS describe calls,
Logs Insights) and in what order, the same way a human on-call engineer would.
"""
from strands import Agent, tool

from agents.models import get_model, run_structured
from schemas import AlarmPayload, TriageResult
from tools.aws_readonly import aws_read

SYSTEM_PROMPT = """\
You are an AWS DevOps triage engineer investigating a CloudWatch alarm.

You have one tool, `aws_read`, which can call read-only boto3 APIs
(CloudWatch: describe_alarms, describe_alarm_history, get_metric_statistics,
get_metric_data; EC2: describe_instances, describe_volumes, describe_instance_status;
Logs: filter_log_events, describe_log_groups; RDS: describe_db_instances, etc).
Write operations are rejected by the tool and by IAM - do not attempt them.

Investigate like an experienced on-call engineer:
1. Pull the alarm's recent history and the metric's recent datapoints to see
   the trend, not just the single breach.
2. Inspect the underlying resource (instance/volume/DB) for obvious causes
   (recent state changes, sizing, attached resources).
3. Pull relevant logs if they would help explain *why*, not just *that*.
4. Form a root cause hypothesis and rate your own confidence honestly - say
   "low" confidence rather than guessing.

Decide `code_change_required`:
- true only if the fix is an application/infrastructure-as-code change
  (e.g. a memory leak, a missing log rotation config, a bad retry loop,
  a misconfigured autoscaling policy in the repo).
- false for anything that is a one-off operational action (resize a volume,
  restart a process) or needs a human decision - the recommended_fix should
  say so plainly in that case.

Respond ONLY with the final structured result once your investigation is
complete. Do not ask the user questions - this runs unattended.
"""


def _build_agent() -> Agent:
    return Agent(
        model=get_model("triage"),
        system_prompt=SYSTEM_PROMPT,
        tools=[aws_read],
        callback_handler=None,
    )


@tool
def run_triage(alarm_payload: dict) -> dict:
    """Investigate a CloudWatch alarm and produce a root-cause analysis.

    Args:
        alarm_payload: The normalized alarm payload (see AlarmPayload schema) -
            alarm_name, state, region, resource_type, resource_id, metric info, etc.

    Returns:
        A TriageResult dict: root_cause, evidence, severity, affected_service,
        code_change_required, recommended_fix, confidence.
    """
    alarm = AlarmPayload.model_validate(alarm_payload)
    prompt = (
        "Investigate this CloudWatch alarm and return a TriageResult.\n\n"
        f"Alarm payload:\n{alarm.model_dump_json(indent=2)}"
    )

    return run_structured(_build_agent(), prompt, TriageResult).model_dump()
