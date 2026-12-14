"""
One place that decides which LLM each agent runs on, and one helper for
getting a validated pydantic object back from an agent run.

Tests replace `get_model` with a scripted fake model (see tests/fakes.py), so
the whole pipeline - real tools, real git, real agent loop - runs offline
without Bedrock.
"""
from typing import Literal

from botocore.config import Config
from pydantic import BaseModel
from strands import Agent
from strands.models import BedrockModel

from config import settings

Role = Literal["orchestrator", "triage", "remediation", "pr"]

_MODEL_IDS = {
    "orchestrator": lambda: settings.ORCHESTRATOR_MODEL_ID,
    "triage": lambda: settings.TRIAGE_MODEL_ID,
    "remediation": lambda: settings.REMEDIATION_MODEL_ID,
    "pr": lambda: settings.PR_AGENT_MODEL_ID,
}


def get_model(role: Role):
    """Bedrock model for an agent role, with retries tuned for long agent runs."""
    return BedrockModel(
        model_id=_MODEL_IDS[role](),
        region_name=settings.AWS_REGION,
        boto_client_config=Config(
            retries={"max_attempts": 8, "mode": "adaptive"},
            read_timeout=300,
        ),
    )


def run_structured[T: BaseModel](agent: Agent, prompt: str, output_model: type[T]) -> T:
    """Run an agent to completion and return its validated structured output."""
    result = agent(prompt, structured_output_model=output_model)
    output = result.structured_output
    if output is None:
        raise RuntimeError(f"Agent finished without producing a {output_model.__name__}")
    return output
