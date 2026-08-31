"""
PR specialist: writes the PR title/description and raises the PR. Kept
separate from the remediation agent (per the requested architecture) so the
"did we change code" and "did we successfully open a PR for review" concerns
have independent, auditable outcomes reported back through the SRE orchestrator.
"""
from strands import Agent, tool

from config import settings
from schemas import PRResult, RemediationResult, TriageResult
from tools.pull_request import open_pull_request

SYSTEM_PROMPT = """\
You write clear, reviewer-friendly pull request descriptions for automated
incident remediations, then open the PR.

The PR body must include, in this order:
1. A one-line summary of the incident (from the triage root cause).
2. What was changed and why (from the remediation summary/files changed).
3. The RITM number, for traceability.
4. An explicit line: "Opened automatically by the SRE remediation pipeline -
   requires human review before merge."

Use `open_pull_request` exactly once. If remediation reported changes_made=false,
do not call the tool - return pr_created=false with reason_skipped explaining
there was nothing to open a PR for.
"""


def _build_agent() -> Agent:
    return Agent(
        model=settings.PR_AGENT_MODEL_ID,
        system_prompt=SYSTEM_PROMPT,
        tools=[open_pull_request],
    )


@tool
def run_pr_agent(triage_result: dict, remediation_result: dict, ritm_number: str) -> dict:
    """Raise a pull request for a completed remediation.

    Args:
        triage_result: The TriageResult dict from run_triage.
        remediation_result: The RemediationResult dict from run_remediation.
        ritm_number: The case's RITM number.

    Returns:
        A PRResult dict: pr_created, pr_url, pr_number, reason_skipped.
    """
    remediation = RemediationResult.model_validate(remediation_result)
    if not remediation.changes_made:
        return PRResult(
            pr_created=False,
            reason_skipped="No code changes were made during remediation.",
        ).model_dump()

    triage = TriageResult.model_validate(triage_result)
    agent = _build_agent()

    prompt = (
        f"Triage result:\n{triage.model_dump_json(indent=2)}\n\n"
        f"Remediation result:\n{remediation.model_dump_json(indent=2)}\n\n"
        f"RITM: {ritm_number}\n\n"
        "Write the PR description and open the pull request now."
    )

    result: PRResult = agent.structured_output(PRResult, prompt)
    return result.model_dump()
