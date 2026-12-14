import pytest
from git import Repo

from conftest import GIT_TOKEN
from tools import git_ops


@pytest.fixture
def https_remote(demo_repo, tmp_path, monkeypatch):
    """Make https://github.com/acme/demo-service.git resolve to the local bare repo,
    with and without the injected token, so the real token code path runs."""
    gitconfig = tmp_path / "gitconfig"
    bare_parent = demo_repo["bare"].parent
    gitconfig.write_text(
        f'[url "file://{bare_parent}/"]\n'
        f"\tinsteadOf = https://x-access-token:{GIT_TOKEN}@github.com/acme/\n"
        f"\tinsteadOf = https://github.com/acme/\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    return "https://github.com/acme/demo-service.git"


def _clone(url, case="RITM0000001"):
    return git_ops.clone_repository._tool_func(repo_url=url, base_branch="main", ritm_number=case)["local_path"]


def test_token_is_used_but_never_stored(aws, https_remote, demo_repo):
    local = _clone(https_remote)
    config = (git_ops.Path(local) / ".git" / "config").read_text()
    assert GIT_TOKEN not in config
    assert Repo(local).remotes.origin.url == https_remote

    branch = git_ops.create_remediation_branch._tool_func(local_path=local, ritm_number="RITM0000001")["branch_name"]
    (git_ops.Path(local) / "NOTE.md").write_text("fix\n")
    result = git_ops.commit_and_push._tool_func(local_path=local, branch_name=branch, commit_message="fix")

    assert result["changes_made"] is True
    assert result["files_changed"] == ["NOTE.md"]
    assert demo_repo["git"]("rev-parse", branch) == result["commit_sha"]
    assert GIT_TOKEN not in (git_ops.Path(local) / ".git" / "config").read_text()
    assert git_ops.recorded_push(local)["branch_name"] == branch


def test_refuses_to_push_base_branch(aws, demo_repo):
    local = _clone(demo_repo["url"])
    (git_ops.Path(local) / "NOTE.md").write_text("fix\n")
    result = git_ops.commit_and_push._tool_func(local_path=local, branch_name="main", commit_message="x")
    assert result["changes_made"] is False
    assert "Refusing to push" in result["error"]
    assert demo_repo["git"]("rev-parse", "main") == demo_repo["main_sha"]


def test_refuses_branch_name_mismatch(aws, demo_repo):
    local = _clone(demo_repo["url"])
    git_ops.create_remediation_branch._tool_func(local_path=local, ritm_number="x")
    result = git_ops.commit_and_push._tool_func(
        local_path=local, branch_name="auto-remediation/other", commit_message="x"
    )
    assert "Refusing to push" in result["error"]


def test_nothing_to_commit(aws, demo_repo):
    local = _clone(demo_repo["url"])
    branch = git_ops.create_remediation_branch._tool_func(local_path=local, ritm_number="x")["branch_name"]
    (git_ops.Path(local) / "app" / "__pycache__").mkdir()
    (git_ops.Path(local) / "app" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    result = git_ops.commit_and_push._tool_func(local_path=local, branch_name=branch, commit_message="x")
    assert result == {"changes_made": False, "files_changed": [], "commit_sha": None}


def test_branch_names_are_unique_and_safe(aws, demo_repo):
    local = _clone(demo_repo["url"], case="N/A weird case")
    branch = git_ops.create_remediation_branch._tool_func(local_path=local, ritm_number="N/A weird case")["branch_name"]
    assert branch.startswith("auto-remediation/n_a_weird_case-")
    assert " " not in branch
