"""
SRE orchestrator: the single entrypoint agent. It never touches AWS metrics,
git, or PR APIs directly - it only calls the three specialist agents (each
wrapped as a tool, per the "agents as tools" pattern) and the RITM/SNS/repo
tools, and it is the only agent that talks to any of them. Specialists always
report back through the orchestrator; they never call each other.
"""
from strands import Agent

from agents.models import get_model, run_structured
from agents.pr_agent import run_pr_agent
from agents.remediation_agent import run_remediation
from agents.triage_agent import run_triage
from config import settings
from schemas import AlarmPayload, CaseOutcome
from tools.notifications import publish_sns_notification
from tools.repo_resolver import resolve_repo_for_resource
from tools.servicenow import add_ritm_work_note, create_ritm, get_ritm

_RITM_STEPS = """\
1. RITM first: if the alarm payload already has a ritm_number, call get_ritm
   to confirm it exists. If it does not have one, call create_ritm using the
   alarm details. Add a work note that automated triage is starting.

2. Triage: call run_triage with the full alarm payload. When it returns, add
   a work note to the RITM summarizing the root cause, severity, and whether
   a code change is required.
"""

_NO_RITM_STEPS = """\
1. Triage: call run_triage with the full alarm payload. (RITM integration is
   disabled in this environment - there is no ticket to update; just carry
   the triage result forward to the next steps.)
"""

_RITM_TAIL_NOTES = """\
Always add a work note after every stage - the RITM is the audit trail for
this whole run. Never skip a stage silently.
"""

_NO_RITM_TAIL_NOTES = """\
RITM integration is disabled - do not attempt to call any RITM tool, none is
available. Use ritm_number "N/A" in the final CaseOutcome.
"""

_SYSTEM_PROMPT_TEMPLATE = """\
You are the SRE Orchestrator for automated incident response. You run a fixed
pipeline for every CloudWatch alarm you receive, in this order:

{ritm_steps}
3. Decide:
   - If triage.code_change_required is false, do NOT call remediation or the
     PR agent. {no_action_note} publish an SNS notification summarizing the
     finding, and finish with status "triaged_no_action".
   - If true, continue to step 4.

4. Repo resolution: call resolve_repo_for_resource using the alarm's
   resource_type/resource_id/region. If repo_url comes back empty, {no_repo_note}
   notify via SNS, and finish with status "failed".

5. Remediation: call run_remediation with the triage result, the resolved
   repo_url/default_branch, and the RITM number (or "N/A" if RITM is disabled).
   {remediation_note}

6. PR: if remediation.changes_made is true, call run_pr_agent with the triage
   and remediation results and the RITM number. {pr_note}

7. Close out: {closeout_note} publish one SNS notification with the outcome
   and PR link (if any), and return the final CaseOutcome. Set status to
   "resolved" if a PR was opened, "remediated_pending_review" if changes were
   made but the PR failed, "triaged_no_action" if no code change was needed,
   or "failed" if you could not complete the pipeline.

{tail_notes}
Respond ONLY with the final CaseOutcome once the case is closed out.
"""


def _system_prompt() -> str:
    if settings.RITM_ENABLED:
        return _SYSTEM_PROMPT_TEMPLATE.format(
            ritm_steps=_RITM_STEPS,
            no_action_note="Add a final work note with the recommended manual action,",
            no_repo_note="add a work note explaining automated remediation isn't possible for this resource (no repo mapping found),",
            remediation_note="Add a work note summarizing what was changed (or that no change was needed after investigation).",
            pr_note="Add a work note with the PR URL (or the reason it was skipped/failed).",
            closeout_note="Add a final work note summarizing the whole case,",
            tail_notes=_RITM_TAIL_NOTES,
        )
    return _SYSTEM_PROMPT_TEMPLATE.format(
        ritm_steps=_NO_RITM_STEPS,
        no_action_note="Note the recommended manual action in your summary,",
        no_repo_note="note in your summary that automated remediation isn't possible for this resource (no repo mapping found),",
        remediation_note="",
        pr_note="",
        closeout_note="Summarize the whole case,",
        tail_notes=_NO_RITM_TAIL_NOTES,
    )


def _build_agent() -> Agent:
    tools = [
        resolve_repo_for_resource,
        run_triage,
        run_remediation,
        run_pr_agent,
        publish_sns_notification,
    ]
    if settings.RITM_ENABLED:
        tools = [get_ritm, create_ritm, add_ritm_work_note, *tools]

    return Agent(
        model=get_model("orchestrator"),
        system_prompt=_system_prompt(),
        tools=tools,
        callback_handler=None,
    )


def handle_alarm(alarm_payload: dict) -> dict:
    """Entry point called by the AgentCore Runtime handler for every invocation."""
    alarm = AlarmPayload.model_validate(alarm_payload)
    prompt = (
        "A CloudWatch alarm fired. Run the full incident-response pipeline "
        f"for it now.\n\nAlarm payload:\n{alarm.model_dump_json(indent=2)}"
    )

    return run_structured(_build_agent(), prompt, CaseOutcome).model_dump()
