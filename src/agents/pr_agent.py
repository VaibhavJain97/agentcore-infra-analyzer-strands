"""
PR specialist: writes a reviewer-friendly PR title/description, then the PR is
opened in code on the branch the remediation step actually pushed. Kept
separate from the remediation agent so "did we change code" and "did we open
a PR for review" have independent, auditable outcomes reported back through
the SRE orchestrator.
"""
from pydantic import BaseModel, Field
from strands import Agent, tool

from agents.models import get_model, run_structured
from schemas import PRResult, RemediationResult, TriageResult
from tools.pull_request import open_pull_request

REVIEW_FOOTER = (
    "\n\n---\n_Opened automatically by the SRE remediation pipeline - "
    "requires human review before merge._"
)

SYSTEM_PROMPT = """\
You write clear, reviewer-friendly pull request titles and descriptions for
automated incident remediations.

Title: under 72 characters, imperative mood, mention the affected service.

The body must include, in this order:
1. A one-line summary of the incident (from the triage root cause).
2. What was changed and why (from the remediation summary and files changed).
3. Key evidence from triage, as a short bullet list.
4. The case/RITM number, for traceability.
5. What a reviewer should check before merging.

Respond ONLY with the structured title and body.
"""


class PRDraft(BaseModel):
    title: str = Field(description="PR title, under 72 characters")
    body: str = Field(description="PR description in GitHub markdown")


def _build_agent() -> Agent:
    return Agent(model=get_model("pr"), system_prompt=SYSTEM_PROMPT, tools=[], callback_handler=None)


@tool
def run_pr_agent(triage_result: dict, remediation_result: dict, ritm_number: str) -> dict:
    """Raise a pull request for a completed remediation.

    Args:
        triage_result: The TriageResult dict from run_triage.
        remediation_result: The RemediationResult dict from run_remediation.
        ritm_number: The case's RITM number, or "N/A".

    Returns:
        A PRResult dict: pr_created, pr_url, pr_number, reason_skipped.
    """
    remediation = RemediationResult.model_validate(remediation_result)
    if not remediation.changes_made or not remediation.branch_name:
        return PRResult(
            pr_created=False,
            reason_skipped="No code changes were pushed during remediation.",
        ).model_dump()

    triage = TriageResult.model_validate(triage_result)
    prompt = (
        f"Triage result:\n{triage.model_dump_json(indent=2)}\n\n"
        f"Remediation result:\n{remediation.model_dump_json(indent=2)}\n\n"
        f"RITM: {ritm_number}\n\n"
        "Write the PR title and description."
    )
    draft = run_structured(_build_agent(), prompt, PRDraft)

    result = open_pull_request(
        repo_url=remediation.repo_url,
        branch_name=remediation.branch_name,
        base_branch=remediation.base_branch,
        title=draft.title[:120],
        body=draft.body + REVIEW_FOOTER,
    )
    return PRResult.model_validate(result).model_dump()
