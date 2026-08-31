"""
Git primitives for the remediation agent: clone, branch, commit, push.

Deliberately *not* a "find the code" tool - there is no search/index API here.
The remediation agent is given generic file tools (strands_tools.editor /
file_read / file_write / shell) and explores the cloned working tree with its
own reasoning, exactly like a human would after `git clone`.
"""
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

import boto3
from git import Repo
from strands import tool

from config import settings


def _git_token() -> str:
    if not settings.GIT_TOKEN_SECRET_ID:
        raise RuntimeError("GIT_TOKEN_SECRET_ID is not configured")
    sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
    secret = json.loads(sm.get_secret_value(SecretId=settings.GIT_TOKEN_SECRET_ID)["SecretString"])
    return secret["token"]


def _authenticated_url(repo_url: str) -> str:
    """Injects an x-access-token into an https:// git URL. CodeCommit/SSH remotes
    should instead rely on the execution role / mounted SSH key - swap this out
    if GIT_PROVIDER == 'codecommit'."""
    token = _git_token()
    parsed = urlparse(repo_url)
    if parsed.scheme != "https":
        return repo_url
    netloc = f"x-access-token:{token}@{parsed.netloc}"
    return parsed._replace(netloc=netloc).geturl()


def _workspace_path(ritm_number: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", ritm_number)
    return Path(settings.WORKDIR_ROOT) / safe


@tool
def clone_repository(repo_url: str, base_branch: str, ritm_number: str) -> dict:
    """Clone a repository into a fresh workspace for this case.

    Args:
        repo_url: The repository's clone URL (https).
        base_branch: Branch to check out (e.g. 'main').
        ritm_number: The case's RITM number, used to namespace the workspace dir.

    Returns:
        A dict with local_path (pass this to every other file/git tool in this case).
    """
    local_path = _workspace_path(ritm_number)
    if local_path.exists():
        shutil.rmtree(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)

    auth_url = _authenticated_url(repo_url)
    Repo.clone_from(auth_url, local_path, branch=base_branch, depth=50)
    return {"local_path": str(local_path)}


@tool
def create_remediation_branch(local_path: str, ritm_number: str) -> dict:
    """Create and check out a new branch for the fix, off the currently checked-out branch.

    Args:
        local_path: The workspace path returned by clone_repository.
        ritm_number: The case's RITM number, used in the branch name.

    Returns:
        A dict with the created branch_name.
    """
    branch_name = f"auto-remediation/{ritm_number.lower()}"
    repo = Repo(local_path)
    repo.git.checkout("-b", branch_name)
    return {"branch_name": branch_name}


@tool
def commit_and_push(local_path: str, branch_name: str, commit_message: str) -> dict:
    """Stage all changes, commit, and push the branch to origin.

    Args:
        local_path: The workspace path returned by clone_repository.
        branch_name: The branch created by create_remediation_branch.
        commit_message: Commit message describing the fix (reference the RITM number).

    Returns:
        A dict with commit_sha and files_changed. changes_made=False if there was
        nothing to commit - treat that as "investigation found no code change needed".
    """
    repo = Repo(local_path)
    repo.git.add(A=True)
    if not repo.is_dirty(untracked_files=False) and not repo.index.diff("HEAD"):
        return {"changes_made": False, "files_changed": [], "commit_sha": None}

    diff_files = [d.a_path for d in repo.index.diff("HEAD")]
    author = repo.config_reader().get_value("user", "email", default=None)
    if author is None:
        repo.config_writer().set_value("user", "name", "SRE Remediation Agent").release()
        repo.config_writer().set_value("user", "email", "sre-remediation-agent@bots.local").release()

    commit = repo.index.commit(commit_message)
    origin = repo.remote(name="origin")
    origin.push(refspec=f"{branch_name}:{branch_name}")

    return {"changes_made": True, "files_changed": diff_files, "commit_sha": commit.hexsha}
