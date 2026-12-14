import pytest
import responses

from config import settings
from tools.pull_request import open_pull_request, owner_repo_from_url


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/acme/demo-service.git",
        "https://github.com/acme/demo-service",
        "git@github.com:acme/demo-service.git",
        "https://ghe.example.com/acme/demo-service.git",
        "file:///tmp/remotes/acme/demo-service.git",
    ],
)
def test_owner_repo_parsing(url):
    assert owner_repo_from_url(url) == ("acme", "demo-service")


def test_existing_pr_is_reported_not_raised(aws, github_api):
    github_api.replace(responses.POST, "https://api.github.com/repos/acme/demo-service/pulls",
                       json={"message": "A pull request already exists"}, status=422)
    out = open_pull_request("https://github.com/acme/demo-service.git", "auto-remediation/x", "main", "t", "b")
    assert out["pr_created"] is False
    assert "already exists" in out["reason_skipped"]


def test_unsupported_provider(monkeypatch):
    monkeypatch.setattr(settings, "GIT_PROVIDER", "gitlab")
    out = open_pull_request("https://gitlab.com/a/b.git", "x", "main", "t", "b")
    assert out["pr_created"] is False and "gitlab" in out["reason_skipped"]
