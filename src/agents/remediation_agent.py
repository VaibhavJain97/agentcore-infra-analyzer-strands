"""
Remediation specialist: given a root-cause analysis and a repo, it clones the
repo and finds + fixes the relevant code itself. No code-search/index tool is
provided on purpose - only generic file primitives (read/write/edit/shell).
The LLM does the actual searching and reasoning, driven by the system prompt.

What gets reported back (changes_made, branch, commit, files) comes from the
git tools' own record of what was pushed, not from the model's summary.
"""
import shutil
import uuid

from strands import Agent, tool
from strands.vended_tools import edit, read, shell, write

from agents.models import get_model, run_structured
from schemas import RemediationResult, TriageResult
from tools.git_ops import (
    clone_repository,
    commit_and_push,
    create_remediation_branch,
    recorded_push,
    workspace_path,
)

SYSTEM_PROMPT = """\
You are a senior software engineer performing an automated remediation for an
infrastructure incident. You have already been given the on-call engineer's
root-cause analysis - trust it, but verify against the actual code before
changing anything.

You have these tools:
- clone_repository / create_remediation_branch / commit_and_push (git)
- shell: read-only exploration (`ls`, `find`, `grep`, `cat`, `git log`) and
  running the repo's existing tests. Each call starts a fresh shell in an
  unrelated directory, so always `cd <local_path> && ...` or use absolute paths.
  Never use shell to modify files or run git commit/push.
- read, write, edit: file access. Paths must be absolute (under local_path).

Workflow, in order:
1. clone_repository, then explore the working tree yourself: read the
   directory structure, then grep/read the files that are plausibly related
   to the root cause (by service name, error message, resource name mentioned
   in the analysis). There is no search tool that does this for you.
2. Once you've located the relevant code and understand it, create_remediation_branch.
3. Make the minimal code change that addresses the root cause. Do not refactor
   unrelated code. Do not add new dependencies unless strictly necessary.
4. If the repo has an obvious fast test/lint command (e.g. a Makefile target,
   package.json script, or Python tests next to what you changed), run it and
   fix any failures before proceeding.
5. commit_and_push with a clear commit message referencing the case reference
   and summarizing the fix.

If, after exploring, you determine the root cause does NOT actually correspond
to a code change (e.g. the analysis was wrong, or the fix is config/ops-only),
stop without committing anything and say so plainly in your summary -
changes_made must be false in that case. Never force a change just to have
something to report.

Respond ONLY with the final structured result once you are done.
"""


def _build_agent() -> Agent:
    return Agent(
        model=get_model("remediation"),
        system_prompt=SYSTEM_PROMPT,
        tools=[clone_repository, create_remediation_branch, commit_and_push, shell, read, write, edit],
        callback_handler=None,
    )


def _case_ref(ritm_number: str) -> str:
    """A unique workspace/branch reference, even when RITM is disabled ("N/A")."""
    if ritm_number and ritm_number.strip().upper() not in {"N/A", "NA", "NONE", ""}:
        return ritm_number.strip()
    return f"case-{uuid.uuid4().hex[:8]}"


@tool
def run_remediation(triage_result: dict, repo_url: str, base_branch: str, ritm_number: str) -> dict:
    """Attempt an automated code fix for a triaged incident.

    Args:
        triage_result: The TriageResult dict produced by run_triage.
        repo_url: Repo clone URL resolved from the resource's tags/project key.
        base_branch: Base branch to branch off of.
        ritm_number: The case's RITM number, or "N/A" when RITM is disabled.

    Returns:
        A RemediationResult dict: changes_made, summary, repo_url, branch_name,
        base_branch, files_changed, commit_sha, notes.
    """
    triage = TriageResult.model_validate(triage_result)
    case_ref = _case_ref(ritm_number)
    local_path = workspace_path(case_ref)

    prompt = (
        "Root cause analysis from the on-call triage engineer:\n\n"
        f"{triage.model_dump_json(indent=2)}\n\n"
        f"Repository to fix: {repo_url}\n"
        f"Base branch: {base_branch}\n"
        f"Case reference (pass as ritm_number to the git tools): {case_ref}\n\n"
        "Investigate the repo, make the fix if one is warranted, and report back."
    )

    try:
        result = run_structured(_build_agent(), prompt, RemediationResult)
        pushed = recorded_push(str(local_path))
    finally:
        shutil.rmtree(local_path, ignore_errors=True)

    # Ground truth from git, whatever the model wrote.
    result.repo_url = repo_url
    result.base_branch = base_branch
    if pushed:
        result.changes_made = True
        result.branch_name = pushed["branch_name"]
        result.commit_sha = pushed["commit_sha"]
        result.files_changed = pushed["files_changed"]
    else:
        if result.changes_made:
            result.notes = ((result.notes or "") + " [Model reported changes but nothing was pushed.]").strip()
        result.changes_made = False
        result.branch_name = None
        result.commit_sha = None
        result.files_changed = []
    return result.model_dump()
