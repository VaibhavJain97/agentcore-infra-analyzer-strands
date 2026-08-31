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

## Testing end-to-end without ServiceNow

RITM integration is opt-in: leave `SNOW_INSTANCE_URL`/`SNOW_AUTH_SECRET_ID`
(or the Terraform vars `snow_instance_url`/`snow_auth_secret_arn`) unset and
`config.RITM_ENABLED` is `False` — the orchestrator's system prompt and tool
list drop every RITM step entirely (no crash, no placeholder ticket calls),
and the final `CaseOutcome.ritm_number` comes back `"N/A"`. Everything else —
triage, repo resolution, remediation, PR creation, SNS — works exactly the
same. You still need `GIT_TOKEN_SECRET_ID` (a real PAT in Secrets Manager)
since the remediation/PR agents need to actually clone and push.

Three tiers, cheapest/fastest first:

**1. In-process, no Docker, no AgentCore.** Calls `handle_alarm()` directly
with your local AWS credentials — the fastest loop for iterating on prompts:

```bash
export AWS_REGION=us-east-1
export GIT_TOKEN_SECRET_ID=arn:aws:secretsmanager:us-east-1:<acct>:secret:git-token
export REPO_TAG_KEY=Repo GIT_DEFAULT_BASE_BRANCH=main
# SNOW_* left unset -> RITM skipped. SNS_TOPIC_ARN left unset -> SNS publish no-ops.
cd src && PYTHONPATH=. python ../tests/local_invoke.py ../tests/sample_ebs_alarm_payload.json
```

Before running this for real, tag a real EC2 instance (`Repo` = your test
repo's clone URL) and point `tests/sample_ebs_alarm_payload.json`'s
`resource_id` at it — the triage agent will call live CloudWatch/EC2 APIs
for that instance. See the note at the top of `lambda/handler.py`: an "EBS
volume disk utilization" alarm in practice is almost always the CloudWatch
Agent's `disk_used_percent` metric under the `CWAgent` namespace, keyed to
the *instance* (not the volume) — that's what the sample payload models.

**2. Docker container, no AgentCore/Terraform yet.** Confirms the container
itself (the `bedrock_agentcore` HTTP entrypoint, port 8080) works before
involving AWS deploy machinery:

```bash
docker buildx build --platform linux/arm64 -t sre-orchestrator:local --load .
docker run --rm -p 8080:8080 \
  -e AWS_REGION -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e GIT_TOKEN_SECRET_ID=arn:aws:secretsmanager:... \
  sre-orchestrator:local
# in another shell:
curl -s -X POST localhost:8080/invocations \
  -H 'Content-Type: application/json' \
  -d @tests/sample_ebs_alarm_payload.json | jq .
```

(Passing AWS creds through env vars like this is fine for a local smoke test;
the real deployment uses the execution role instead — nothing to change in
code either way.)

**3. Full deploy — real alarm through EventBridge/Lambda/AgentCore.** This is
what your question is really asking about, and yes, it's the whole point of
this repo:

```bash
# push the image (see Deploy section above), then:
cd terraform
terraform apply \
  -var="git_token_secret_arn=arn:aws:secretsmanager:...:secret:git-token" \
  -var="snow_instance_url=" -var="snow_auth_secret_arn="   # explicit empty = RITM off
```

Then either wait for a real disk-utilization alarm, or fire one on demand
without waiting for real disk pressure:

```bash
aws cloudwatch set-alarm-state \
  --alarm-name checkout-service-disk-utilization-high \
  --state-value ALARM \
  --state-reason "manual test trigger"
```

That flips the alarm to ALARM state, EventBridge fires the rule, Lambda
normalizes the event and calls `invoke_agent_runtime`, and you can watch it
end-to-end in CloudWatch Logs for both the Lambda and the AgentCore Runtime.
If a PR actually gets opened against your test repo, that's the pipeline
working — merge/close it like any other test PR when you're done.

Each agent module also exposes a plain function (`run_triage`,
`run_remediation`, `run_pr_agent`) individually callable the same way as
`handle_alarm` above, if you want to test one stage in isolation.
