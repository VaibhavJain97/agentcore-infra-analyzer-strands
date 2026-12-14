"""
Shared fixtures. Everything here is offline: AWS is moto, GitHub/ServiceNow
are `responses` mocks, the "remote" git repo is a local bare repo, and the
LLM is tests/fakes.ScriptedModel.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Must be set before `config` is imported anywhere.
os.environ.update(
    {
        "AWS_REGION": "us-east-1",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "GIT_TOKEN_SECRET_ID": "git-token",
        "GIT_PROVIDER": "github",
        "WORKDIR_ROOT": "/tmp/sre-agent-tests/workspaces",
    }
)
for var in ("SNOW_INSTANCE_URL", "SNOW_AUTH_SECRET_ID", "SNS_TOPIC_ARN", "PROJECT_REPO_TABLE"):
    os.environ.pop(var, None)

sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "lambda"))
sys.path.insert(0, str(ROOT / "tests"))

import boto3  # noqa: E402
import pytest  # noqa: E402
import responses as responses_lib  # noqa: E402
from moto import mock_aws  # noqa: E402

from config import settings  # noqa: E402

GIT_TOKEN = "ghp_TEST_TOKEN_must_never_leak"
DEMO_SERVICE = ROOT / "e2e" / "demo-service"


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "WORKDIR_ROOT", str(tmp_path / "workspaces"))
    monkeypatch.setattr(settings, "RITM_ENABLED", False)
    monkeypatch.setattr(settings, "SNOW_INSTANCE_URL", "")
    monkeypatch.setattr(settings, "SNOW_AUTH_SECRET_ID", "")
    monkeypatch.setattr(settings, "SNS_TOPIC_ARN", "")
    from tools import git_ops

    git_ops.PUSH_LOG.clear()


@pytest.fixture
def aws():
    """moto-backed AWS with the git token secret, an SNS topic and an SQS queue
    subscribed to it (so tests can read what was published)."""
    with mock_aws():
        boto3.client("secretsmanager").create_secret(Name="git-token", SecretString=json.dumps({"token": GIT_TOKEN}))
        yield


@pytest.fixture
def sns_queue(aws, monkeypatch):
    sns, sqs = boto3.client("sns"), boto3.client("sqs")
    topic_arn = sns.create_topic(Name="ops-alerts")["TopicArn"]
    queue_url = sqs.create_queue(QueueName="ops-alerts-test")["QueueUrl"]
    queue_arn = sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sns.subscribe(TopicArn=topic_arn, Protocol="sqs", Endpoint=queue_arn)
    monkeypatch.setattr(settings, "SNS_TOPIC_ARN", topic_arn)

    def read_messages() -> list[dict]:
        msgs = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10).get("Messages", [])
        return [json.loads(m["Body"]) for m in msgs]

    return read_messages


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def demo_repo(tmp_path) -> dict:
    """A bare 'remote' repo seeded with e2e/demo-service on main. The path ends in
    acme/demo-service.git so the PR code parses owner=acme repo=demo-service."""
    seed = tmp_path / "seed"
    shutil.copytree(DEMO_SERVICE, seed, ignore=shutil.ignore_patterns("__pycache__"))
    _git("init", "-q", "-b", "main", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "initial", cwd=seed)

    bare = tmp_path / "remotes" / "acme" / "demo-service.git"
    bare.parent.mkdir(parents=True)
    _git("clone", "-q", "--bare", str(seed), str(bare), cwd=tmp_path)
    return {
        "url": f"file://{bare}",
        "bare": bare,
        "main_sha": _git("rev-parse", "main", cwd=bare),
        "git": lambda *a: _git(*a, cwd=bare),
    }


@pytest.fixture
def tagged_instance(aws, demo_repo) -> str:
    ec2 = boto3.client("ec2")
    image_id = ec2.describe_images()["Images"][0]["ImageId"]
    instance_id = ec2.run_instances(ImageId=image_id, MinCount=1, MaxCount=1, InstanceType="t3.micro")["Instances"][0][
        "InstanceId"
    ]
    ec2.create_tags(
        Resources=[instance_id],
        Tags=[{"Key": "Repo", "Value": demo_repo["url"]}, {"Key": "ProjectKey", "Value": "demo-service"}],
    )
    boto3.client("cloudwatch").put_metric_alarm(
        AlarmName="demo-service-disk-utilization-high",
        MetricName="disk_used_percent",
        Namespace="CWAgent",
        Statistic="Average",
        Period=300,
        EvaluationPeriods=1,
        Threshold=90.0,
        ComparisonOperator="GreaterThanThreshold",
        Dimensions=[{"Name": "InstanceId", "Value": instance_id}],
    )
    return instance_id


@pytest.fixture
def github_api():
    """Mocks the GitHub 'create pull request' API and records the requests."""
    with responses_lib.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.add_passthru("https://sts.amazonaws.com")
        rsps.add(
            responses_lib.POST,
            "https://api.github.com/repos/acme/demo-service/pulls",
            json={"html_url": "https://github.com/acme/demo-service/pull/7", "number": 7},
            status=201,
        )
        yield rsps


@pytest.fixture
def scripted(monkeypatch):
    """Install ScriptedModels per agent role: scripted(orchestrator=..., triage=...)."""
    from agents import pr_agent, remediation_agent, sre_orchestrator, triage_agent

    modules = {
        "orchestrator": sre_orchestrator,
        "triage": triage_agent,
        "remediation": remediation_agent,
        "pr": pr_agent,
    }

    def install(**models):
        for role, model in models.items():
            monkeypatch.setattr(modules[role], "get_model", lambda _role, m=model: m)

    return install


def alarm_payload(instance_id: str, **overrides) -> dict:
    payload = {
        "alarm_name": "demo-service-disk-utilization-high",
        "alarm_description": "Root volume disk utilization above 90%",
        "state": "ALARM",
        "region": "us-east-1",
        "account_id": "123456789012",
        "resource_type": "ec2_instance",
        "resource_id": instance_id,
        "metric_namespace": "CWAgent",
        "metric_name": "disk_used_percent",
        "threshold": 90.0,
        "event_id": "11111111-2222-3333-4444-555555555555",
    }
    payload.update(overrides)
    return payload
