"""
Live end-to-end test: real CloudWatch alarm -> EventBridge -> Lambda ->
AgentCore Runtime -> Bedrock agents -> git push -> GitHub PR.

It fires the fixture alarm, then waits for (1) the CASE_OUTCOME log line from
the runtime and (2) an auto-remediation PR on the demo repo, and checks the
PR actually fixes the planted bug. Exits 0 on pass, 1 on fail.

    export GITHUB_TOKEN=...   # read access to the demo repo (closing the PR needs write)
    python e2e/run_live_e2e.py \
        --alarm-name sre-e2e-demo-service-disk-utilization-high \
        --repo you/sre-agent-demo-service \
        --runtime-id <terraform output agent_runtime_id> \
        --close-pr

Uses your current AWS credentials (cloudwatch:SetAlarmState, logs:FilterLogEvents).
"""
import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime

import boto3
import requests

GITHUB_API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")


def log(msg: str) -> None:
    print(f"[{datetime.now(UTC):%H:%M:%S}] {msg}", flush=True)


def gh(method: str, path: str, **kwargs) -> requests.Response:
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    resp = requests.request(method, f"{GITHUB_API}{path}", headers=headers, timeout=30, **kwargs)
    resp.raise_for_status()
    return resp


def fire_alarm(cw, alarm_name: str) -> None:
    # EventBridge only emits on a state *change*, so go via OK first.
    cw.set_alarm_state(AlarmName=alarm_name, StateValue="OK", StateReason="E2E reset")
    time.sleep(5)
    cw.set_alarm_state(AlarmName=alarm_name, StateValue="ALARM", StateReason="E2E test trigger")


def find_case_outcome(logs, log_group: str, alarm_name: str, since_ms: int) -> dict | None:
    try:
        events = logs.filter_log_events(
            logGroupName=log_group, startTime=since_ms, filterPattern='"CASE_OUTCOME" OR "CASE_FAILED"'
        ).get("events", [])
    except logs.exceptions.ResourceNotFoundException:
        return None
    for event in events:
        msg = event["message"]
        if "CASE_FAILED" in msg and alarm_name in msg:
            return {"status": "crashed", "log": msg}
        if "CASE_OUTCOME" in msg:
            outcome = json.loads(msg.split("CASE_OUTCOME ", 1)[1])
            if outcome.get("alarm_name") == alarm_name:
                return outcome
    return None


def find_pr(repo: str, since: datetime) -> dict | None:
    for pr in gh("GET", f"/repos/{repo}/pulls", params={"state": "all", "sort": "created", "direction": "desc"}).json():
        created = datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00"))
        if pr["head"]["ref"].startswith("auto-remediation/") and created >= since:
            return pr
    return None


def check_pr(repo: str, pr: dict) -> list[str]:
    """Return a list of problems with the PR (empty = good)."""
    problems = []
    files = gh("GET", f"/repos/{repo}/pulls/{pr['number']}/files").json()
    names = [f["filename"] for f in files]
    if "app/logging_config.py" not in names:
        problems.append(f"PR doesn't touch app/logging_config.py (changed: {names})")
    patch = "".join(f.get("patch", "") for f in files)
    if "Rotating" not in patch and "TimedRotating" not in patch and "maxBytes" not in patch:
        problems.append("PR diff doesn't add log rotation")
    if any("__pycache__" in n or n.endswith(".pyc") for n in names):
        problems.append(f"PR contains build artifacts: {names}")
    if "requires human review before merge" not in (pr.get("body") or ""):
        problems.append("PR body is missing the human-review footer")
    if pr["base"]["ref"] != "main":
        problems.append(f"PR targets {pr['base']['ref']}, expected main")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alarm-name", required=True)
    ap.add_argument("--repo", required=True, help="owner/name of the demo repo")
    ap.add_argument("--runtime-id", required=True, help="terraform output agent_runtime_id")
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    ap.add_argument("--timeout", type=int, default=1500, help="seconds to wait (default 25 min)")
    ap.add_argument("--close-pr", action="store_true", help="close the PR and delete its branch afterwards")
    args = ap.parse_args()

    cw = boto3.client("cloudwatch", region_name=args.region)
    logs = boto3.client("logs", region_name=args.region)
    log_group = f"/aws/bedrock-agentcore/runtimes/{args.runtime_id}-DEFAULT"

    started = datetime.now(UTC)
    since_ms = int(started.timestamp() * 1000)
    log(f"Firing alarm {args.alarm_name}")
    fire_alarm(cw, args.alarm_name)

    outcome, pr = None, None
    deadline = time.time() + args.timeout
    try:
        while time.time() < deadline and (outcome is None or (pr is None and outcome.get("status") == "resolved")):
            time.sleep(20)
            outcome = outcome or find_case_outcome(logs, log_group, args.alarm_name, since_ms)
            pr = pr or find_pr(args.repo, started)
            log(f"waiting... outcome={'yes' if outcome else 'no'} pr={'#' + str(pr['number']) if pr else 'no'}")
    finally:
        cw.set_alarm_state(AlarmName=args.alarm_name, StateValue="OK", StateReason="E2E finished")

    problems = []
    if outcome is None:
        problems.append(f"No CASE_OUTCOME in {log_group} within {args.timeout}s - check the Lambda and runtime logs")
    else:
        log(f"Case outcome: status={outcome.get('status')}")
        log(f"  root cause: {outcome.get('triage', {}).get('root_cause')}")
        if outcome.get("status") != "resolved":
            problems.append(f"Case status is {outcome.get('status')!r}, expected 'resolved'")
    if pr is None:
        problems.append("No auto-remediation PR was opened")
    else:
        log(f"PR: {pr['html_url']}")
        problems += check_pr(args.repo, pr)
        if args.close_pr:
            gh("PATCH", f"/repos/{args.repo}/pulls/{pr['number']}", json={"state": "closed"})
            gh("DELETE", f"/repos/{args.repo}/git/refs/heads/{pr['head']['ref']}")
            log("Closed the PR and deleted its branch")

    elapsed = (datetime.now(UTC) - started).total_seconds()
    if problems:
        log(f"E2E FAILED after {elapsed:.0f}s:")
        for p in problems:
            log(f"  - {p}")
        return 1
    log(f"E2E PASSED in {elapsed:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
