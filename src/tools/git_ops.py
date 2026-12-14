"""
Git primitives for the remediation agent: clone, branch, commit, push.

Deliberately *not* a "find the code" tool - there is no search/index API here.
The remediation agent explores the cloned working tree with generic file and
shell tools, exactly like a human would after `git clone`.

Safety rules enforced here in code, whatever the model asks for:
- The git token is used only for the clone/push network calls and is scrubbed
  from the workspace's remote URL, so the agent's shell tool can't read it
  from .git/config or push on its own.
- Pushes only ever go to an `auto-remediation/...` branch, never to the base
  branch.
- Every successful push is recorded in PUSH_LOG, and run_remediation reports
  what git actually did from that record, not what the model claims it did.
"""
import json
import re
import shutil
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import boto3
from git import Repo
from strands import tool

from config import settings

BRANCH_PREFIX = "auto-remediation/"
BOT_NAME = "SRE Remediation Agent"
BOT_EMAIL = "sre-remediation-agent@bots.local"

# Never commit build/test artifacts the agent's test runs leave behind, even in
# repos with no .gitignore for them.
ARTIFACT_EXCLUDES = [
    ":(exclude,glob)**/__pycache__/**",
    ":(exclude,glob)**/*.pyc",
    ":(exclude,glob)**/.pytest_cache/**",
    ":(exclude,glob)**/node_modules/**",
    ":(exclude,glob)**/.venv/**",
    ":(exclude,glob)**/.tox/**",
    ":(exclude,glob)**/.mypy_cache/**",
    ":(exclude,glob)**/.ruff_cache/**",
]

# local_path -> {"branch_name", "commit_sha", "files_changed"} for pushes made this process.
PUSH_LOG: dict[str, dict] = {}
_push_log_lock = threading.Lock()


def _git_token() -> str:
    if not settings.GIT_TOKEN_SECRET_ID:
        raise RuntimeError("GIT_TOKEN_SECRET_ID is not configured")
    sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
    secret = json.loads(sm.get_secret_value(SecretId=settings.GIT_TOKEN_SECRET_ID)["SecretString"])
    return secret["token"]


def _authenticated_url(repo_url: str) -> str:
    """Inject an x-access-token into an https:// URL. Other schemes (file://,
    ssh, CodeCommit via credential helper) are returned unchanged."""
    parsed = urlparse(repo_url)
    if parsed.scheme != "https":
        return repo_url
    netloc = f"x-access-token:{_git_token()}@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    return parsed._replace(netloc=netloc).geturl()


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", value).strip("_").lower() or "case"


def workspace_path(case_ref: str) -> Path:
    return Path(settings.WORKDIR_ROOT) / _slug(case_ref)


def recorded_push(local_path: str) -> dict | None:
    with _push_log_lock:
        return PUSH_LOG.get(str(Path(local_path)))


@tool
def clone_repository(repo_url: str, base_branch: str, ritm_number: str) -> dict:
    """Clone a repository into a fresh workspace for this case.

    Args:
        repo_url: The repository's clone URL.
        base_branch: Branch to check out (e.g. 'main').
        ritm_number: The case reference you were given, used to name the workspace dir.

    Returns:
        A dict with local_path (an absolute path; pass it to every other tool in this case).
    """
    local_path = workspace_path(ritm_number)
    if local_path.exists():
        shutil.rmtree(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    with _push_log_lock:
        PUSH_LOG.pop(str(local_path), None)

    repo = Repo.clone_from(_authenticated_url(repo_url), local_path, branch=base_branch, depth=50)
    repo.remotes.origin.set_url(repo_url)  # scrub the token from .git/config
    with repo.config_writer() as cw:
        cw.set_value("user", "name", BOT_NAME)
        cw.set_value("user", "email", BOT_EMAIL)
    return {"local_path": str(local_path)}


@tool
def create_remediation_branch(local_path: str, ritm_number: str) -> dict:
    """Create and check out a new branch for the fix, off the currently checked-out branch.

    Args:
        local_path: The workspace path returned by clone_repository.
        ritm_number: The case reference, used in the branch name.

    Returns:
        A dict with the created branch_name.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    branch_name = f"{BRANCH_PREFIX}{_slug(ritm_number)}-{stamp}"
    Repo(local_path).git.checkout("-b", branch_name)
    return {"branch_name": branch_name}


@tool
def commit_and_push(local_path: str, branch_name: str, commit_message: str) -> dict:
    """Stage all changes, commit, and push the remediation branch to origin.

    Args:
        local_path: The workspace path returned by clone_repository.
        branch_name: The branch created by create_remediation_branch.
        commit_message: Commit message describing the fix (reference the case/RITM).

    Returns:
        A dict with changes_made, commit_sha and files_changed. changes_made=False
        means there was nothing to commit.
    """
    repo = Repo(local_path)
    current = repo.active_branch.name
    if not branch_name.startswith(BRANCH_PREFIX) or current != branch_name:
        return {
            "changes_made": False,
            "error": f"Refusing to push: must be on a branch created by create_remediation_branch "
            f"(prefix '{BRANCH_PREFIX}'); currently on '{current}', asked for '{branch_name}'.",
        }

    repo.git.add("-A", "--", ".", *ARTIFACT_EXCLUDES)
    staged = repo.index.diff("HEAD")
    if not staged:
        return {"changes_made": False, "files_changed": [], "commit_sha": None}

    files_changed = sorted({d.a_path or d.b_path for d in staged})
    commit = repo.index.commit(commit_message)
    repo.git.push(_authenticated_url(repo.remotes.origin.url), f"HEAD:refs/heads/{branch_name}")

    record = {"branch_name": branch_name, "commit_sha": commit.hexsha, "files_changed": files_changed}
    with _push_log_lock:
        PUSH_LOG[str(Path(local_path))] = record
    return {"changes_made": True, **record}
