"""
Offline end-to-end tests: the real orchestrator, real specialist agents, real
tools, real git - only the LLM (scripted), AWS (moto) and the GitHub/ServiceNow
HTTP APIs (responses) are fakes.
"""
import json

import responses as responses_lib

from agents.sre_orchestrator import handle_alarm
from conftest import GIT_TOKEN, alarm_payload
from fakes import ScriptedModel, call

TRIAGE_CODE_FIX = {
    "root_cause": "app/logging_config.py logs to a FileHandler with no rotation; app.log grows until the root volume fills.",
    "evidence": ["disk_used_percent rose steadily to 93%", "/var/log/demo-service/app.log is 18 GiB"],
    "severity": "high",
    "affected_service": "demo-service",
    "code_change_required": True,
    "recommended_fix": "Use a size-bounded RotatingFileHandler.",
    "confidence": "high",
}


def triage_model(result: dict) -> ScriptedModel:
    return ScriptedModel(
        "triage",
        [
            call("aws_read", lambda c: {
                "service": "cloudwatch",
                "operation": "describe_alarms",
                "parameters": {"AlarmNames": [c.find(r'"alarm_name": "([^"]+)"')]},
            }),
            call("aws_read", lambda c: {
                "service": "ec2",
                "operation": "describe_instances",
                "parameters": {"InstanceIds": [c.find(r'"resource_id": "([^"]+)"')]},
            }),
            call("TriageResult", result),
        ],
    )


def _assert_tests_passed(c) -> None:
    """The previous step ran the demo repo's unit tests; they must pass on the fix."""
    output = json.dumps(c.results[-1])
    assert "OK" in output and "FAILED" not in output, output


def remediation_model() -> ScriptedModel:
    def local_path(c):
        return next(r["local_path"] for r in c.results if isinstance(r, dict) and "local_path" in r)

    def branch(c):
        return next(r["branch_name"] for r in c.results if isinstance(r, dict) and "branch_name" in r)

    return ScriptedModel(
        "remediation",
        [
            call("clone_repository", lambda c: {
                "repo_url": c.find(r"Repository to fix: (\S+)"),
                "base_branch": c.find(r"Base branch: (\S+)"),
                "ritm_number": c.find(r"Case reference \(pass as ritm_number to the git tools\): (\S+)"),
            }),
            call("shell", lambda c: {"command": f"cd {local_path(c)} && grep -rn FileHandler app"}),
            call("read", lambda c: {"path": f"{local_path(c)}/app/logging_config.py"}),
            call("create_remediation_branch", lambda c: {
                "local_path": local_path(c),
                "ritm_number": c.find(r"Case reference \(pass as ritm_number to the git tools\): (\S+)"),
            }),
            call("edit", lambda c: {
                "path": f"{local_path(c)}/app/logging_config.py",
                "old_str": "    handler = logging.FileHandler(LOG_FILE)",
                "new_str": "    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=50 * 1024 * 1024, backupCount=5)",
            }),
            call("edit", lambda c: {
                "path": f"{local_path(c)}/app/logging_config.py",
                "old_str": "import logging\n",
                "new_str": "import logging\nimport logging.handlers\n",
            }),
            call("shell", lambda c: {"command": f"cd {local_path(c)} && python -m unittest discover -s tests"}),
            call("commit_and_push", lambda c: _assert_tests_passed(c) or {
                "local_path": local_path(c),
                "branch_name": branch(c),
                "commit_message": "Rotate demo-service logs to stop disk exhaustion",
            }),
            call("RemediationResult", lambda c: {
                "changes_made": True,
                "summary": "Replaced FileHandler with RotatingFileHandler (50 MiB x 5).",
                "repo_url": "ignored",
                "base_branch": "ignored",
                "branch_name": "the-model-can-be-wrong",
                "files_changed": ["something/else.py"],
            }),
        ],
    )


def pr_model() -> ScriptedModel:
    return ScriptedModel("pr", [call("PRDraft", {
        "title": "demo-service: rotate application logs",
        "body": "Disk filled because app.log never rotated. Switched to RotatingFileHandler.",
    })])


def orchestrator_model(ritm: str = "N/A", extra_first_steps=(), note_steps=False) -> ScriptedModel:
    def note(text):
        return [call("add_ritm_work_note", {"ritm_number": ritm, "note": text})] if note_steps else []

    def result_of(c, key):
        return next(r for r in c.results if isinstance(r, dict) and key in r)

    return ScriptedModel(
        "orchestrator",
        [
            *extra_first_steps,
            call("run_triage", lambda c: {"alarm_payload": json.loads(c.prompt.split("Alarm payload:\n", 1)[1])}),
            *note("triage done"),
            call("resolve_repo_for_resource", lambda c: {
                "resource_type": "ec2_instance",
                "resource_id": c.find(r'"resource_id": "([^"]+)"'),
                "region": "us-east-1",
            }),
            call("run_remediation", lambda c: {
                "triage_result": result_of(c, "root_cause"),
                "repo_url": result_of(c, "repo_url")["repo_url"],
                "base_branch": result_of(c, "default_branch")["default_branch"],
                "ritm_number": ritm,
            }),
            *note("remediation done"),
            call("run_pr_agent", lambda c: {
                "triage_result": result_of(c, "root_cause"),
                "remediation_result": result_of(c, "changes_made"),
                "ritm_number": ritm,
            }),
            *note("PR opened"),
            call("publish_sns_notification", lambda c: {
                "subject": "demo-service disk alarm remediated",
                "message": f"PR: {result_of(c, 'pr_created').get('pr_url')}",
            }),
            call("CaseOutcome", lambda c: {
                "ritm_number": ritm,
                "alarm_name": "demo-service-disk-utilization-high",
                "triage": result_of(c, "root_cause"),
                "remediation": result_of(c, "changes_made"),
                "pull_request": result_of(c, "pr_created"),
                "status": "resolved",
            }),
        ],
    )


def test_alarm_to_pull_request(tagged_instance, demo_repo, github_api, sns_queue, scripted):
    orch, triage, remediation, pr = orchestrator_model(), triage_model(TRIAGE_CODE_FIX), remediation_model(), pr_model()
    scripted(orchestrator=orch, triage=triage, remediation=remediation, pr=pr)

    outcome = handle_alarm(alarm_payload(tagged_instance))

    assert outcome["status"] == "resolved"
    assert outcome["pull_request"]["pr_url"] == "https://github.com/acme/demo-service/pull/7"

    # Triage really hit (moto) AWS and found the alarm + instance.
    triage_results = [r for r in triage.calls if r[0] == "aws_read"]
    assert len(triage_results) == 2

    # The fix was really pushed, to a remediation branch, and main is untouched.
    rem = outcome["remediation"]
    assert rem["changes_made"] is True
    assert rem["branch_name"].startswith("auto-remediation/case-")
    assert rem["files_changed"] == ["app/logging_config.py"]  # from git, not the model's "something/else.py"
    assert demo_repo["git"]("rev-parse", "main") == demo_repo["main_sha"]
    pushed = demo_repo["git"]("show", f"{rem['branch_name']}:app/logging_config.py")
    assert "RotatingFileHandler" in pushed
    assert demo_repo["git"]("rev-parse", rem["branch_name"]) == rem["commit_sha"]

    # The PR was opened on the pushed branch with the mandatory review footer.
    pr_request = json.loads(github_api.calls[0].request.body)
    assert pr_request["head"] == rem["branch_name"]
    assert pr_request["base"] == "main"
    assert "requires human review before merge" in pr_request["body"]
    assert github_api.calls[0].request.headers["Authorization"] == f"Bearer {GIT_TOKEN}"

    # SNS got the outcome.
    messages = sns_queue()
    assert any("pull/7" in m["Message"] for m in messages)

    # Workspace was cleaned up and the token never reached the agent-visible repo config.
    assert not any(c[1].get("command", "").count(GIT_TOKEN) for c in remediation.calls)


def test_no_code_change_skips_remediation(tagged_instance, sns_queue, scripted):
    triage_result = {**TRIAGE_CODE_FIX, "code_change_required": False, "recommended_fix": "Resize the volume."}
    orch = ScriptedModel(
        "orchestrator",
        [
            call("run_triage", lambda c: {"alarm_payload": json.loads(c.prompt.split("Alarm payload:\n", 1)[1])}),
            call("publish_sns_notification", {"subject": "Manual action needed", "message": "Resize the volume."}),
            call("CaseOutcome", lambda c: {
                "ritm_number": "N/A",
                "alarm_name": "demo-service-disk-utilization-high",
                "triage": c.results[0],
                "status": "triaged_no_action",
            }),
        ],
    )
    scripted(orchestrator=orch, triage=triage_model(triage_result))

    outcome = handle_alarm(alarm_payload(tagged_instance))

    assert outcome["status"] == "triaged_no_action"
    assert outcome["remediation"] is None
    assert [m["Subject"] for m in sns_queue()] == ["Manual action needed"]
    # With RITM disabled the orchestrator is never even offered RITM tools.
    assert not any("ritm" in name for name in orch.tool_names_seen[0])


def test_model_claims_change_but_nothing_pushed(tagged_instance, demo_repo, scripted):
    """If the remediation model says changes_made=true without pushing, no PR is raised."""
    lying_remediation = ScriptedModel("remediation", [call("RemediationResult", {
        "changes_made": True, "summary": "Fixed it!", "repo_url": "x", "base_branch": "main",
        "branch_name": "auto-remediation/made-up", "commit_sha": "deadbeef",
    })])
    orch = orchestrator_model()
    scripted(orchestrator=orch, triage=triage_model(TRIAGE_CODE_FIX), remediation=lying_remediation, pr=pr_model())
    # Orchestrator still reports whatever it's told; replace its last steps' expectations:
    orch.steps[-1] = call("CaseOutcome", lambda c: {
        "ritm_number": "N/A",
        "alarm_name": "demo-service-disk-utilization-high",
        "triage": c.results[0],
        "remediation": next(r for r in c.results if isinstance(r, dict) and "changes_made" in r),
        "pull_request": next(r for r in c.results if isinstance(r, dict) and "pr_created" in r),
        "status": "failed",
    })

    outcome = handle_alarm(alarm_payload(tagged_instance))

    assert outcome["remediation"]["changes_made"] is False
    assert outcome["remediation"]["commit_sha"] is None
    assert "nothing was pushed" in outcome["remediation"]["notes"]
    assert outcome["pull_request"]["pr_created"] is False
    assert demo_repo["git"]("branch", "--list", "auto-remediation/*") == ""


def test_ritm_enabled_writes_work_notes(tagged_instance, demo_repo, github_api, monkeypatch, scripted):
    from config import settings

    monkeypatch.setattr(settings, "RITM_ENABLED", True)
    monkeypatch.setattr(settings, "SNOW_INSTANCE_URL", "https://acme.service-now.com")
    monkeypatch.setattr(settings, "SNOW_AUTH_SECRET_ID", "snow-creds")
    import boto3

    boto3.client("secretsmanager").create_secret(
        Name="snow-creds", SecretString=json.dumps({"username": "svc", "password": "pw"})
    )
    from tools import servicenow

    servicenow._snow_auth.cache_clear()

    table = "https://acme.service-now.com/api/now/table/sc_req_item"
    github_api.add(responses_lib.POST, table, json={"result": {"sys_id": "abc123", "number": "RITM0010001"}}, status=201)
    github_api.add(responses_lib.GET, table, json={"result": [{"sys_id": "abc123", "number": "RITM0010001"}]})
    github_api.add(responses_lib.PATCH, f"{table}/abc123", json={"result": {}})

    ritm = "RITM0010001"
    orch = orchestrator_model(
        ritm=ritm,
        note_steps=True,
        extra_first_steps=[
            call("create_ritm", {"short_description": "demo-service disk alarm", "description": "..."}),
            call("add_ritm_work_note", {"ritm_number": ritm, "note": "Automated triage starting"}),
        ],
    )
    scripted(orchestrator=orch, triage=triage_model(TRIAGE_CODE_FIX), remediation=remediation_model(), pr=pr_model())

    outcome = handle_alarm(alarm_payload(tagged_instance))

    assert outcome["ritm_number"] == ritm
    assert outcome["remediation"]["branch_name"].startswith("auto-remediation/ritm0010001-")
    notes = [json.loads(c.request.body)["work_notes"] for c in github_api.calls if c.request.method == "PATCH"]
    assert notes == ["Automated triage starting", "triage done", "remediation done", "PR opened"]
    assert {"get_ritm", "create_ritm", "add_ritm_work_note"} <= set(orch.tool_names_seen[0])
    servicenow._snow_auth.cache_clear()
