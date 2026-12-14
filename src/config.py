"""
Central configuration, sourced entirely from environment variables so the same
container image works unchanged across dev/stage/prod - only the AgentCore
Runtime's environment_variables block (set in Terraform) differs per env.
"""
import os


def _env(name: str, default: str | None = None, required: bool = False) -> str:
    val = os.environ.get(name, default)
    if required and not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val or ""


class Settings:
    # --- AWS ---
    AWS_REGION: str = _env("AWS_REGION", "us-east-1")

    # --- Bedrock model IDs (one per agent so cost/quality can be tuned independently) ---
    # NOTE: Bedrock model catalog IDs (incl. cross-region inference profile prefixes like
    # "us.anthropic....") are managed by AWS independently of the Anthropic API's model
    # names, change over time, and vary by region/account access. Confirm the current
    # IDs with `aws bedrock list-inference-profiles` / `list-foundation-models` in your
    # account before deploying - do not trust the defaults below blindly.
    ORCHESTRATOR_MODEL_ID: str = _env(
        "ORCHESTRATOR_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    )
    TRIAGE_MODEL_ID: str = _env(
        "TRIAGE_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    )
    REMEDIATION_MODEL_ID: str = _env(
        "REMEDIATION_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    )
    PR_AGENT_MODEL_ID: str = _env(
        "PR_AGENT_MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    )

    # --- ServiceNow ---
    SNOW_INSTANCE_URL: str = _env("SNOW_INSTANCE_URL")  # e.g. https://yourcompany.service-now.com
    SNOW_AUTH_SECRET_ID: str = _env("SNOW_AUTH_SECRET_ID")  # Secrets Manager secret id -> {"username","password"} or {"token"}
    # RITM integration is opt-in: leave both of the above unset (e.g. for local/dev
    # testing) and the orchestrator skips every RITM step instead of failing.
    RITM_ENABLED: bool = bool(SNOW_INSTANCE_URL and SNOW_AUTH_SECRET_ID)

    # --- SNS ---
    SNS_TOPIC_ARN: str = _env("SNS_TOPIC_ARN")

    # --- Git / source control ---
    GIT_PROVIDER: str = _env("GIT_PROVIDER", "github")  # github | gitlab | bitbucket | codecommit
    GIT_TOKEN_SECRET_ID: str = _env("GIT_TOKEN_SECRET_ID")  # Secrets Manager secret id -> {"token": "..."}
    GIT_DEFAULT_BASE_BRANCH: str = _env("GIT_DEFAULT_BASE_BRANCH", "main")
    GITHUB_API_URL: str = _env("GITHUB_API_URL", "https://api.github.com")  # GitHub Enterprise: https://ghe.example.com/api/v3
    WORKDIR_ROOT: str = _env("WORKDIR_ROOT", "/tmp/remediation-workspace")

    # --- Repo resolution ---
    # Tag keys read off the alarm's underlying resource (EC2 instance / EBS volume / etc.)
    # to figure out which repo owns the code for a given piece of infra.
    REPO_TAG_KEY: str = _env("REPO_TAG_KEY", "Repo")
    PROJECT_KEY_TAG_KEY: str = _env("PROJECT_KEY_TAG_KEY", "ProjectKey")
    # Optional: DynamoDB table mapping project_key -> {repo_url, default_branch, ...}
    # when a straight tag isn't enough (monorepos, multiple services per instance, etc).
    PROJECT_REPO_TABLE: str = _env("PROJECT_REPO_TABLE", "")


settings = Settings()
