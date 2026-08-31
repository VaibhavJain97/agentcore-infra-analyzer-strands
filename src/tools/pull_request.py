"""
Pull request creation. Implemented for GitHub's REST API by default; swap the
body of `_create_github_pr` (or add `_create_gitlab_mr` / CodeCommit's
create_pull_request boto3 call) if GIT_PROVIDER differs - the @tool interface
below stays the same either way.
"""
import json
import re

import boto3
import requests
from strands import tool

from config import settings


def _git_token() -> str:
    sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
    secret = json.loads(sm.get_secret_value(SecretId=settings.GIT_TOKEN_SECRET_ID)["SecretString"])
    return secret["token"]


def _owner_repo_from_url(repo_url: str) -> tuple[str, str]:
    # Handles both https://github.com/owner/repo(.git) and git@github.com:owner/repo.git
    match = re.search(r"github\.com[/:]([^/]+)/([^/.]+?)(\.git)?$", repo_url.strip())
    if not match:
        raise ValueError(f"Could not parse owner/repo from {repo_url}")
    return match.group(1), match.group(2)


def _create_github_pr(repo_url: str, head_branch: str, base_branch: str, title: str, body: str) -> dict:
    owner, repo = _owner_repo_from_url(repo_url)
    resp = requests.post(
        f"https://api.github.com/repos/{owner}/{repo}/pulls",
        headers={
            "Authorization": f"Bearer {_git_token()}",
            "Accept": "application/vnd.github+json",
        },
        json={"title": title, "head": head_branch, "base": base_branch, "body": body},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    return {"pr_created": True, "pr_url": data["html_url"], "pr_number": data["number"]}


@tool
def open_pull_request(repo_url: str, branch_name: str, base_branch: str, title: str, body: str) -> dict:
    """Open a pull request for a remediation branch that has already been pushed.

    Args:
        repo_url: The repository's URL.
        branch_name: The head branch (created and pushed by the remediation agent).
        base_branch: The base branch to merge into.
        title: PR title.
        body: PR description - include the root cause, the fix, the RITM number,
            and a note that this was opened by an automated remediation agent
            and needs human review before merge.

    Returns:
        A PRResult dict: pr_created, pr_url, pr_number, reason_skipped.
    """
    if settings.GIT_PROVIDER != "github":
        return {
            "pr_created": False,
            "reason_skipped": f"GIT_PROVIDER={settings.GIT_PROVIDER} is not implemented in open_pull_request "
            "- add a _create_<provider>_pr() branch in tools/pull_request.py",
        }
    return _create_github_pr(repo_url, branch_name, base_branch, title, body)
