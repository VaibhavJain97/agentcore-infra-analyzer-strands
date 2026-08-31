"""
Remediation specialist: given a root-cause analysis and a repo, it clones the
repo and finds + fixes the relevant code itself. No code-search/index tool is
provided on purpose - only generic file primitives (list/read/write/shell),
same as `strands_tools.editor` gives a coding agent. The LLM does the actual
searching and reasoning, driven by a strong system prompt.
"""
from strands import Agent, tool
from strands_tools import editor, file_read, file_write, shell

from config import settings
from schemas import RemediationResult, TriageResult
from tools.git_ops import clone_repository, commit_and_push, create_remediation_branch

SYSTEM_PROMPT = """\
You are a senior software engineer performing an automated remediation for an
infrastructure incident. You have already been given the on-call engineer's
root-cause analysis - trust it, but verify against the actual code before
changing anything.

You have these tools:
- clone_repository / create_remediation_branch / commit_and_push (git)
- shell (read-only exploration only: `ls`, `find`, `grep`, `cat`, running the
  repo's existing test suite - never use it to bypass the file-write tools)
- file_read, file_write, editor (str_replace-style file edits)

Workflow, in order:
1. clone_repository, then explore the working tree yourself: read the
   directory structure, then grep/read the files that are plausibly related
   to the root cause (by service name, error message, resource name mentioned
   in the analysis). There is no search tool that does this for you - use
   `shell` (grep/find) and `file_read` the way a human engineer would.
2. Once you've located the relevant code and understand it, create_remediation_branch.
3. Make the minimal code change that addresses the root cause. Do not refactor
   unrelated code. Do not add new dependencies unless strictly necessary.
4. If the repo has an obvious fast test/lint command (e.g. a Makefile target,
   package.json script, or Python test file next to what you changed), run it
   via `shell` and fix any failures before proceeding.
5. commit_and_push with a clear commit message referencing the RITM number and
   summarizing the fix.

If, after exploring, you determine the root cause does NOT actually correspond
to a code change (e.g. the analysis was wrong, or the fix is config/ops-only),
stop without committing anything and say so plainly in your summary -
changes_made must be false in that case. Never force a change just to have
something to report.

Respond ONLY with the final structured result once you are done.
"""


def _build_agent() -> Agent:
    return Agent(
        model=settings.REMEDIATION_MODEL_ID,
        system_prompt=SYSTEM_PROMPT,
        tools=[clone_repository, create_remediation_branch, commit_and_push, shell, file_read, file_write, editor],
    )


@tool
def run_remediation(triage_result: dict, repo_url: str, base_branch: str, ritm_number: str) -> dict:
    """Attempt an automated code fix for a triaged incident.

    Args:
        triage_result: The TriageResult dict produced by run_triage.
        repo_url: Repo clone URL resolved from the resource's tags/project key.
        base_branch: Base branch to branch off of.
        ritm_number: The case's RITM number (used for branch naming and workspace isolation).

    Returns:
        A RemediationResult dict: changes_made, summary, repo_url, branch_name,
        base_branch, files_changed, commit_sha, notes.
    """
    triage = TriageResult.model_validate(triage_result)
    agent = _build_agent()

    prompt = (
        "Root cause analysis from the on-call triage engineer:\n\n"
        f"{triage.model_dump_json(indent=2)}\n\n"
        f"Repository to fix: {repo_url}\n"
        f"Base branch: {base_branch}\n"
        f"RITM: {ritm_number}\n\n"
        "Investigate the repo, make the fix if one is warranted, and report back."
    )

    result: RemediationResult = agent.structured_output(RemediationResult, prompt)
    # Belt-and-suspenders: make sure the fields the orchestrator relies on are
    # always populated correctly regardless of what the model echoed back.
    result.repo_url = repo_url
    result.base_branch = base_branch
    return result.model_dump()
