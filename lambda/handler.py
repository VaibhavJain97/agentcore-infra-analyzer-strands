"""
EventBridge target for "CloudWatch Alarm State Change" events. Normalizes the
raw event into the AlarmPayload shape the orchestrator expects and invokes the
AgentCore Runtime.

boto3's bedrock-agentcore data-plane client (`invoke_agent_runtime`) is a very
new API - confirm the exact operation/parameter names against the boto3
version pinned in this Lambda's dependencies before relying on this in prod.
"""
import json
import logging
import os
import uuid

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

AGENT_RUNTIME_ARN = os.environ["AGENT_RUNTIME_ARN"]
AGENT_RUNTIME_QUALIFIER = os.environ.get("AGENT_RUNTIME_QUALIFIER", "DEFAULT")

_agentcore = boto3.client("bedrock-agentcore")

# Which dimension key identifies the underlying resource, per metric namespace.
# NOTE: "EBS volume disk utilization" (filesystem % used) is NOT a native AWS/EBS
# metric - AWS/EBS only has device-level metrics (VolumeReadBytes, BurstBalance,
# VolumeQueueLength, etc), none of which know the filesystem's used %. That number
# comes from the CloudWatch Agent's `disk_used_percent` metric, published under the
# "CWAgent" namespace and dimensioned by the *instance* (InstanceId/device/path),
# not the volume. If your alarm is actually a CWAgent disk_used_percent alarm,
# resource_type comes back "ec2_instance" here, not "ebs_volume" - that's correct,
# just make sure the EC2 instance (not the volume) carries the Repo/ProjectKey tags.
_RESOURCE_DIMENSION_BY_NAMESPACE = {
    "AWS/EBS": ("ebs_volume", "VolumeId"),
    "AWS/EC2": ("ec2_instance", "InstanceId"),
    "AWS/RDS": ("rds_instance", "DBInstanceIdentifier"),
    "CWAgent": ("ec2_instance", "InstanceId"),
}


def _extract_metric(detail: dict) -> dict:
    metrics = detail.get("configuration", {}).get("metrics", [])
    for m in metrics:
        stat = m.get("metricStat")
        if stat:
            return stat.get("metric", {})
    return {}


def _normalize_event(event: dict) -> dict:
    detail = event["detail"]
    metric = _extract_metric(detail)
    namespace = metric.get("namespace", "")
    dimensions = {d["name"]: d["value"] for d in metric.get("dimensions", [])} if isinstance(
        metric.get("dimensions"), list
    ) else metric.get("dimensions", {})

    resource_type, dim_key = _RESOURCE_DIMENSION_BY_NAMESPACE.get(namespace, ("other", None))
    resource_id = dimensions.get(dim_key, "") if dim_key else ""

    return {
        "alarm_name": detail.get("alarmName", ""),
        "alarm_description": detail.get("configuration", {}).get("description"),
        "state": detail.get("state", {}).get("value", ""),
        "region": event.get("region", ""),
        "account_id": event.get("account", ""),
        "resource_type": resource_type,
        "resource_id": resource_id,
        "metric_namespace": namespace,
        "metric_name": metric.get("name"),
        "ritm_number": None,  # set this if an upstream ITSM integration already opened one
        "raw_event": event,
    }


def handler(event: dict, context) -> dict:
    logger.info("EventBridge event: %s", json.dumps(event))
    alarm_payload = _normalize_event(event)

    response = _agentcore.invoke_agent_runtime(
        agentRuntimeArn=AGENT_RUNTIME_ARN,
        qualifier=AGENT_RUNTIME_QUALIFIER,
        runtimeSessionId=str(uuid.uuid4()),
        payload=json.dumps(alarm_payload).encode("utf-8"),
    )

    body = response["response"].read()
    logger.info("Orchestrator response: %s", body)
    return {"statusCode": 200, "body": body.decode("utf-8")}
