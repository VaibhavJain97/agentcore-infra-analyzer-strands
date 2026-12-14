"""
Pull request creation. Implemented for GitHub's REST API (github.com or GitHub
Enterprise via GITHUB_API_URL). Add a `_create_<provider>_pr` function and a
branch in `open_pull_request` for GitLab/Bitbucket/CodeCommit.

This is plain code, not an LLM tool: the PR agent only writes the title and
description, and run_pr_agent opens the PR on the branch git actually pushed.
"""
import json
import re

import boto3
import requests

from config import settings


def _git_token() -> str:
    sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
    secret = json.loads(sm.get_secret_value(SecretId=settings.GIT_TOKEN_SECRET_ID)["SecretString"])
    return secret["token"]


def owner_repo_from_url(repo_url: str) -> tuple[str, str]:
    """owner/repo from https://host/owner/repo(.git) or git@host:owner/repo.git."""
    match = re.search(r"[/:]([^/:]+)/([^/]+?)(?:\.git)?/?$", repo_url.strip())
    if not match:
        raise ValueError(f"Could not parse owner/repo from {repo_url}")
    return match.group(1), match.group(2)


def _create_github_pr(repo_url: str, head_branch: str, base_branch: str, title: str, body: str) -> dict:
    owner, repo = owner_repo_from_url(repo_url)
    resp = requests.post(
        f"{settings.GITHUB_API_URL.rstrip('/')}/repos/{owner}/{repo}/pulls",
        headers={
            "Authorization": f"Bearer {_git_token()}",
            "Accept": "application/vnd.github+json",
        },
        json={"title": title, "head": head_branch, "base": base_branch, "body": body},
        timeout=30,
    )
    if resp.status_code == 422:
        return {"pr_created": False, "reason_skipped": f"GitHub rejected the PR: {resp.text[:500]}"}
    resp.raise_for_status()
    data = resp.json()
    return {"pr_created": True, "pr_url": data["html_url"], "pr_number": data["number"]}


def open_pull_request(repo_url: str, branch_name: str, base_branch: str, title: str, body: str) -> dict:
    """Open a PR for an already-pushed branch. Returns a PRResult-shaped dict."""
    if settings.GIT_PROVIDER != "github":
        return {
            "pr_created": False,
            "reason_skipped": f"GIT_PROVIDER={settings.GIT_PROVIDER} is not implemented "
            "- add a _create_<provider>_pr() function in tools/pull_request.py",
        }
    try:
        return _create_github_pr(repo_url, branch_name, base_branch, title, body)
    except requests.RequestException as exc:
        return {"pr_created": False, "reason_skipped": f"PR API call failed: {exc}"}
