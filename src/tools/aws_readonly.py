"""
Read-only AWS access for the triage agent.

Replaces strands_tools.use_aws (removed in strands-agents-tools 0.9). Unlike a
generic boto3 caller, the read-only rule is enforced here in code, not only by
the IAM role: only allow-listed services, only Describe/Get/List-style
operations (plus a few named read APIs), and a deny-list for "read" calls that
return secrets (instance passwords, user data).
"""
import json

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from strands import tool

from config import settings

ALLOWED_SERVICES = {"cloudwatch", "logs", "ec2", "rds", "autoscaling", "elbv2", "ecs"}
READ_PREFIXES = ("describe_", "get_", "list_")
EXTRA_READ_OPERATIONS = {
    ("logs", "filter_log_events"),
    ("logs", "start_query"),  # Logs Insights; results come back via get_query_results
}
DENIED_OPERATIONS = {
    ("ec2", "get_password_data"),
    ("ec2", "get_launch_template_data"),  # includes user data
    ("ec2", "describe_instance_attribute"),  # can return user data
}
MAX_RESPONSE_CHARS = 20_000


def check_allowed(service: str, operation: str) -> str | None:
    """Return a reason string if the call is not allowed, else None."""
    if service not in ALLOWED_SERVICES:
        return f"service '{service}' is not allowed; allowed: {sorted(ALLOWED_SERVICES)}"
    if (service, operation) in DENIED_OPERATIONS:
        return f"{service}.{operation} is denied (can return secrets)"
    if operation.startswith(READ_PREFIXES) or (service, operation) in EXTRA_READ_OPERATIONS:
        return None
    return f"{service}.{operation} is not a read-only operation"


@tool
def aws_read(service: str, operation: str, parameters: dict | None = None, region: str = "") -> dict:
    """Call a read-only AWS API (boto3 snake_case names) to investigate an incident.

    Examples:
        service="cloudwatch", operation="describe_alarm_history", parameters={"AlarmName": "...", "MaxRecords": 20}
        service="cloudwatch", operation="get_metric_statistics", parameters={...}
        service="ec2", operation="describe_instances", parameters={"InstanceIds": ["i-..."]}
        service="logs", operation="filter_log_events", parameters={"logGroupName": "...", "limit": 50}

    Args:
        service: boto3 client name: cloudwatch, logs, ec2, rds, autoscaling, elbv2 or ecs.
        operation: boto3 method name, e.g. describe_alarms. Only describe_/get_/list_ calls
            (and logs.filter_log_events / logs.start_query) are allowed.
        parameters: Keyword arguments for the call. Timestamps as ISO-8601 strings.
        region: AWS region; defaults to the runtime's region.

    Returns:
        The API response as JSON (truncated if very large), or an error.
    """
    reason = check_allowed(service, operation)
    if reason:
        return {"error": reason}

    client = boto3.client(service, region_name=region or settings.AWS_REGION)
    if not hasattr(client, operation):
        return {"error": f"{service} has no operation '{operation}'"}

    try:
        response = getattr(client, operation)(**(parameters or {}))
    except (ClientError, BotoCoreError, TypeError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}

    response.pop("ResponseMetadata", None)
    text = json.dumps(response, default=str)
    if len(text) > MAX_RESPONSE_CHARS:
        return {
            "truncated": True,
            "note": f"Response was {len(text)} chars; narrow the query (filters, MaxRecords, time range).",
            "partial_json": text[:MAX_RESPONSE_CHARS],
        }
    return {"result": response}
