import boto3
import pytest

from tools.aws_readonly import aws_read, check_allowed


@pytest.mark.parametrize(
    "service,operation",
    [
        ("ec2", "terminate_instances"),
        ("ec2", "modify_volume"),
        ("cloudwatch", "set_alarm_state"),
        ("cloudwatch", "delete_alarms"),
        ("logs", "put_log_events"),
        ("ec2", "get_password_data"),
        ("ec2", "describe_instance_attribute"),
        ("secretsmanager", "get_secret_value"),
        ("ssm", "get_parameter"),
        ("iam", "list_users"),
        ("s3", "get_object"),
    ],
)
def test_blocks_writes_and_secret_reads(service, operation):
    assert check_allowed(service, operation) is not None


@pytest.mark.parametrize(
    "service,operation",
    [
        ("cloudwatch", "describe_alarm_history"),
        ("cloudwatch", "get_metric_statistics"),
        ("ec2", "describe_volumes"),
        ("logs", "filter_log_events"),
        ("logs", "start_query"),
        ("logs", "get_query_results"),
        ("rds", "describe_db_instances"),
    ],
)
def test_allows_reads(service, operation):
    assert check_allowed(service, operation) is None


def test_real_call_and_errors(tagged_instance):
    out = aws_read._tool_func(service="ec2", operation="describe_instances", parameters={"InstanceIds": [tagged_instance]})
    assert out["result"]["Reservations"][0]["Instances"][0]["InstanceId"] == tagged_instance
    assert "ResponseMetadata" not in out["result"]

    assert "error" in aws_read._tool_func(service="ec2", operation="describe_nothing")
    assert "error" in aws_read._tool_func(service="ec2", operation="describe_instances", parameters={"Bogus": 1})
    blocked = aws_read._tool_func(service="ec2", operation="terminate_instances", parameters={"InstanceIds": [tagged_instance]})
    assert "not a read-only" in blocked["error"]
    state = boto3.client("ec2").describe_instances(InstanceIds=[tagged_instance])
    assert state["Reservations"][0]["Instances"][0]["State"]["Name"] == "running"
