# SRE Infra Analyzer — Strands Agent Orchestration on AgentCore Runtime

Automated CloudWatch-alarm-to-PR incident response, built as Strands Agents
running on AWS Bedrock AgentCore Runtime.

## Flow

```
CloudWatch Alarm -> EventBridge -> Lambda -> AgentCore Runtime (SRE Orchestrator)
                                                    |
                    +-------------------------------+-------------------------------+
                    |                               |                               |
              RITM (ServiceNow)              Triage Agent (tool)           Remediation Agent (tool)
              get/create + work notes         read-only AWS APIs           clone repo, LLM finds &
              at every stage                  -> root cause + fix          edits code, commit+push
                    |                               |                               |
                    +---------------- back to orchestrator ------------------------+
                                                    |
                                          PR Agent (tool) -> opens PR
                                                    |
                                    final RITM work note + SNS notification
```

All four agents are one Strands `Agent` each. Only the **SRE orchestrator**
talks to the other three — they're wrapped as `@tool` functions
(`run_triage`, `run_remediation`, `run_pr_agent`) and called through the
[agents-as-tools pattern](https://strandsagents.com/docs/user-guide/concepts/multi-agent/agents-as-tools/).
Specialists never call each other directly; every result flows back through
the orchestrator, which is also the only agent writing RITM work notes and
publishing to SNS. This matches the architecture as described: RITM is
touched first and after every stage, and the PR step happens "via" the SRE
agent, not as a direct handoff from remediation.

**No code-search tool exists anywhere in this codebase.** The remediation
agent gets generic primitives (`shell`, `file_read`, `file_write`, `editor`
from `strands-agents-tools`, plus `clone_repository`/`create_remediation_branch`/
`commit_and_push` here) and a strong system prompt telling it to explore the
repo itself — the same way a human engineer would after `git clone`. Locating
the code is the model's job, not a tool's.

## Repo layout

```
src/
  app.py                    # AgentCore Runtime entrypoint (BedrockAgentCoreApp)
  config.py                 # env-var settings, one place to see every knob
  schemas.py                 # pydantic contracts between orchestrator <-> agents
  agents/
    sre_orchestrator.py     # the only agent invoked externally
    triage_agent.py         # AWS DevOps root-cause investigation
    remediation_agent.py    # clones repo, LLM-driven code fix
    pr_agent.py              # writes PR description, opens the PR
  tools/
    servicenow.py            # get_ritm / create_ritm / add_ritm_work_note
    notifications.py         # publish_sns_notification
    repo_resolver.py         # resource tags -> repo_url/project_key
    git_ops.py                # clone / branch / commit+push
    pull_request.py           # GitHub PR creation (swap for GitLab/CodeCommit)
lambda/handler.py            # EventBridge -> invoke_agent_runtime
Dockerfile                    # arm64 image for AgentCore Runtime
terraform/                    # ECR, IAM, AgentCore runtime, Lambda, EventBridge, SNS
```

## How remediation finds "its" repo

The remediation agent needs "project key and repo details" without any
hardcoded mapping in a prompt. `tools/repo_resolver.resolve_repo_for_resource`
reads the alarm's underlying AWS resource's own tags (`Repo`, `ProjectKey` by
default — configurable via `REPO_TAG_KEY`/`PROJECT_KEY_TAG_KEY`), with an
optional DynamoDB table (`PROJECT_REPO_TABLE`) as a fallback for cases a tag
alone can't express (monorepos, multiple services per instance). Tag your EC2
instances / EBS volumes accordingly:

```
Repo       = https://github.com/yourorg/checkout-service
ProjectKey = checkout-service
```

## Configuration (environment variables)

All read from `src/config.py`; set them via the AgentCore Runtime's
`environment_variables` (wired in `terraform/agentcore_runtime.tf`):

| Variable | Purpose |
|---|---|
| `ORCHESTRATOR_MODEL_ID`, `TRIAGE_MODEL_ID`, `REMEDIATION_MODEL_ID`, `PR_AGENT_MODEL_ID` | Bedrock model per agent — tune cost/quality independently (e.g. cheaper model for the PR agent) |
| `SNOW_INSTANCE_URL`, `SNOW_AUTH_SECRET_ID` | ServiceNow instance + Secrets Manager secret (`{"username","password"}` or `{"token"}`) |
| `SNS_TOPIC_ARN` | Ops notification topic |
| `GIT_PROVIDER`, `GIT_TOKEN_SECRET_ID`, `GIT_DEFAULT_BASE_BRANCH` | Git provider + PAT secret (`{"token": "..."}`) |
| `REPO_TAG_KEY`, `PROJECT_KEY_TAG_KEY`, `PROJECT_REPO_TABLE` | Repo resolution knobs |

## Things you must confirm/adapt before this runs for real

1. **Bedrock model IDs.** The defaults in `config.py`/`variables.tf` are
   placeholders — Bedrock's model catalog IDs (including cross-region
   inference-profile prefixes like `us.anthropic....`) are managed by AWS
   independently of the Anthropic API and change over time. Run
   `aws bedrock list-inference-profiles` / `list-foundation-models` in your
   account/region and use the real current IDs.
2. **`aws_bedrockagentcore_agent_runtime` Terraform schema.** This resource
   is brand new; I could not reach the Terraform Registry from this sandbox
   to verify the exact argument/block names. `terraform/agentcore_runtime.tf`
   has a comment with the `terraform providers schema` command to check this
   against your pinned provider version before `apply` — expect to adjust
   block nesting. If your `aws` provider version doesn't have it yet, the
   `awscc` provider's `awscc_bedrockagentcore_runtime` (tracks the
   CloudFormation schema) is the fallback.
3. **`boto3` `bedrock-agentcore` `invoke_agent_runtime` call** in
   `lambda/handler.py` — same caveat, it's a new data-plane API; verify
   parameter names against your installed `boto3` version.
4. **PR provider.** `tools/pull_request.py` only implements GitHub. Add a
   branch for GitLab/Bitbucket/CodeCommit if that's what `Repo` tags point to.
5. **`shell` tool has real write power.** The remediation agent's system
   prompt tells it to use `shell` read-only and `file_write`/`editor` for
   changes, but that's a prompt convention, not a hard boundary — the actual
   safety net is the AgentCore session container's isolation plus mandatory
   human PR review before merge. Don't grant this role broader AWS
   permissions than the read-only ones in `iam.tf`.
6. **ServiceNow / git secrets** must exist in Secrets Manager before deploy;
   their ARNs are required Terraform variables (`snow_auth_secret_arn`,
   `git_token_secret_arn`).

## Deploy

```bash
# 1. Build & push the image (must be linux/arm64)
aws ecr get-login-password --region <region> | docker login --username AWS --password-stdin <account>.dkr.ecr.<region>.amazonaws.com
docker buildx build --platform linux/arm64 -t <account>.dkr.ecr.<region>.amazonaws.com/sre-infra-analyzer-orchestrator:latest --push .

# 2. Deploy infra
cd terraform
terraform init
terraform apply \
  -var="snow_instance_url=https://yourco.service-now.com" \
  -var="snow_auth_secret_arn=arn:aws:secretsmanager:...:secret:snow-creds" \
  -var="git_token_secret_arn=arn:aws:secretsmanager:...:secret:git-token"
```

Note the ECR repo (`ecr_repository_url` output) is created by Terraform, so
for a first-time deploy either `terraform apply -target=aws_ecr_repository.orchestrator`
first, or push a placeholder tag before the full apply, then re-push the real
image afterward.

## Local testing

Each agent module exposes a plain function (`run_triage`, `run_remediation`,
`run_pr_agent`, `handle_alarm`) that can be called directly in a Python REPL
with `AWS_REGION`/credentials set locally, without going through AgentCore —
useful for iterating on prompts before a full container build.
