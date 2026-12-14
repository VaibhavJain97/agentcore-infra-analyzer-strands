import boto3

from config import settings
from tools.repo_resolver import resolve_repo_for_resource

resolve = resolve_repo_for_resource._tool_func


def test_resolves_from_instance_tags(tagged_instance, demo_repo):
    out = resolve(resource_type="ec2_instance", resource_id=tagged_instance, region="us-east-1")
    assert out["repo_url"] == demo_repo["url"]
    assert out["project_key"] == "demo-service"
    assert out["default_branch"] == "main"


def test_untagged_resource_returns_empty_repo(aws):
    ec2 = boto3.client("ec2")
    image = ec2.describe_images()["Images"][0]["ImageId"]
    iid = ec2.run_instances(ImageId=image, MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]
    assert resolve(resource_type="ec2_instance", resource_id=iid, region="us-east-1")["repo_url"] == ""
    assert resolve(resource_type="other", resource_id="x", region="us-east-1")["repo_url"] == ""


def test_dynamodb_fallback(aws, monkeypatch):
    ddb = boto3.client("dynamodb")
    ddb.create_table(
        TableName="project-repos",
        KeySchema=[{"AttributeName": "project_key", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "project_key", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.put_item(
        TableName="project-repos",
        Item={"project_key": {"S": "billing"}, "repo_url": {"S": "https://github.com/acme/mono.git"},
              "default_branch": {"S": "develop"}},
    )
    monkeypatch.setattr(settings, "PROJECT_REPO_TABLE", "project-repos")
    ec2 = boto3.client("ec2")
    vol = ec2.create_volume(AvailabilityZone="us-east-1a", Size=8,
                            TagSpecifications=[{"ResourceType": "volume", "Tags": [{"Key": "ProjectKey", "Value": "billing"}]}])
    out = resolve(resource_type="ebs_volume", resource_id=vol["VolumeId"], region="us-east-1")
    assert out["repo_url"] == "https://github.com/acme/mono.git"
    assert out["default_branch"] == "develop"
