"""
Typed contracts passed between the orchestrator and each specialist agent.
Every agent-as-tool function takes/returns plain dicts (Bedrock tool I/O is
JSON), but we validate through these pydantic models at the boundary so a
malformed LLM response fails loudly instead of propagating silently.
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class AlarmPayload(BaseModel):
    """Normalized shape of the EventBridge event the Lambda hands to the orchestrator."""

    alarm_name: str
    alarm_description: Optional[str] = None
    state: str
    region: str
    account_id: str
    resource_type: Literal["ec2_instance", "ebs_volume", "rds_instance", "other"] = "other"
    resource_id: str
    metric_namespace: Optional[str] = None
    metric_name: Optional[str] = None
    threshold: Optional[float] = None
    ritm_number: Optional[str] = Field(
        default=None,
        description="RITM already opened upstream (e.g. by a monitoring/ITSM integration). "
        "If absent, the orchestrator creates one as its first step.",
    )
    raw_event: dict = Field(default_factory=dict)


class TriageResult(BaseModel):
    root_cause: str
    evidence: list[str] = Field(default_factory=list)
    severity: Literal["low", "medium", "high", "critical"]
    affected_service: str
    code_change_required: bool
    recommended_fix: str
    confidence: Literal["low", "medium", "high"]


class RemediationResult(BaseModel):
    changes_made: bool
    summary: str
    repo_url: str
    branch_name: Optional[str] = None
    base_branch: str
    files_changed: list[str] = Field(default_factory=list)
    commit_sha: Optional[str] = None
    notes: Optional[str] = None


class PRResult(BaseModel):
    pr_created: bool
    pr_url: Optional[str] = None
    pr_number: Optional[int] = None
    reason_skipped: Optional[str] = None


class CaseOutcome(BaseModel):
    """Final summary the orchestrator emits back to the Lambda / caller."""

    ritm_number: str
    alarm_name: str
    triage: TriageResult
    remediation: Optional[RemediationResult] = None
    pull_request: Optional[PRResult] = None
    status: Literal["resolved", "remediated_pending_review", "triaged_no_action", "failed"]
