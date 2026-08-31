"""
Resolves "which git repo owns this alarm's resource" without any hardcoded
mapping in the prompt: it reads the resource's own AWS tags. This is what
lets the remediation agent "have project key and repo details with it" -
the info travels with the infra, not with the prompt.
"""
import boto3
from strands import tool

from config import settings


def _get_ec2_tags(instance_id: str, region: str) -> dict:
    ec2 = boto3.client("ec2", region_name=region)
    resp = ec2.describe_tags(Filters=[{"Name": "resource-id", "Values": [instance_id]}])
    return {t["Key"]: t["Value"] for t in resp.get("Tags", [])}


def _get_volume_tags(volume_id: str, region: str) -> dict:
    ec2 = boto3.client("ec2", region_name=region)
    resp = ec2.describe_volumes(VolumeIds=[volume_id])
    volumes = resp.get("Volumes", [])
    if not volumes:
        return {}
    return {t["Key"]: t["Value"] for t in volumes[0].get("Tags", [])}


def _lookup_project_repo_table(project_key: str) -> dict | None:
    if not settings.PROJECT_REPO_TABLE or not project_key:
        return None
    ddb = boto3.resource("dynamodb", region_name=settings.AWS_REGION)
    table = ddb.Table(settings.PROJECT_REPO_TABLE)
    item = table.get_item(Key={"project_key": project_key}).get("Item")
    return item


@tool
def resolve_repo_for_resource(
    resource_type: str, resource_id: str, region: str
) -> dict:
    """Determine which git repository owns the code for an AWS resource, by
    reading its tags (and, if configured, a project-key -> repo lookup table
    for cases where the tag alone isn't specific enough, e.g. monorepos).

    Args:
        resource_type: One of 'ec2_instance', 'ebs_volume', 'rds_instance', 'other'.
        resource_id: The AWS resource id (i-..., vol-..., db instance id, etc).
        region: AWS region the resource lives in.

    Returns:
        A dict with repo_url, project_key, and default_branch (best-effort; any
        field can be empty if the tags/table don't have it - the caller should
        treat an empty repo_url as "cannot remediate automatically").
    """
    if resource_type == "ec2_instance":
        tags = _get_ec2_tags(resource_id, region)
    elif resource_type == "ebs_volume":
        tags = _get_volume_tags(resource_id, region)
    else:
        tags = {}

    repo_url = tags.get(settings.REPO_TAG_KEY, "")
    project_key = tags.get(settings.PROJECT_KEY_TAG_KEY, "")
    default_branch = tags.get("RepoDefaultBranch", "")

    table_entry = _lookup_project_repo_table(project_key)
    if table_entry:
        repo_url = repo_url or table_entry.get("repo_url", "")
        default_branch = default_branch or table_entry.get("default_branch", "")

    return {
        "repo_url": repo_url,
        "project_key": project_key,
        "default_branch": default_branch or settings.GIT_DEFAULT_BASE_BRANCH,
        "tags": tags,
    }
