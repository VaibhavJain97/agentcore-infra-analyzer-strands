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
agent gets generic primitives (`shell`, `read`, `write`, `edit` from
`strands.vended_tools`, plus `clone_repository`/`create_remediation_branch`/
`commit_and_push` here) and a strong system prompt telling it to explore the
repo itself — the same way a human engineer would after `git clone`. Locating
the code is the model's job, not a tool's.

## Guardrails (enforced in code, not just in prompts)

| Risk | Guard |
|---|---|
| Triage agent changes infrastructure | `tools/aws_readonly.py` only allows Describe/Get/List calls on an allow-list of services and blocks reads that return secrets (instance passwords, user data). The IAM role is read-only as a second layer. |
| Agent pushes to `main` | `commit_and_push` refuses any branch that isn't the `auto-remediation/...` branch it created. |
| Git token leaks to the agent | The token is used only for the clone/push network calls; the workspace's `.git/config` never contains it, so the agent's `shell` can't read it or push by itself. |
| Model claims a fix it didn't make | `run_remediation` reports branch, commit and files from git's own record of the push. No push means `changes_made=false` and no PR. |
| PR opened on the wrong branch | The PR agent only writes the title and body; code opens the PR on the branch that was actually pushed, with a mandatory "requires human review" footer. |
| Build junk in the PR | `__pycache__`, `.pyc`, `node_modules`, `.venv` etc. are never staged. |
| Duplicate runs | The Lambda uses the EventBridge event id as the runtime session id, and the runtime ignores an event id it has already accepted. |
| Lambda timeout | The runtime accepts the case and runs it in the background (AgentCore async task), so the Lambda returns in seconds. |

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
    pr_agent.py              # writes PR title/description; code opens the PR
    models.py                # Bedrock model per role + structured-output helper
  tools/
    servicenow.py            # get_ritm / create_ritm / add_ritm_work_note
    notifications.py         # publish_sns_notification
    repo_resolver.py         # resource tags -> repo_url/project_key
    git_ops.py                # clone / branch / commit+push
    pull_request.py           # GitHub / GHE PR creation (add GitLab/CodeCommit here)
    aws_readonly.py           # aws_read: read-only AWS calls for triage (enforced allow-list)
lambda/handler.py            # EventBridge -> invoke_agent_runtime
Dockerfile                    # AgentCore Runtime image (build for linux/arm64)
terraform/                    # ECR, IAM, AgentCore runtime, Lambda, EventBridge, SNS
tests/                        # offline suite: unit tests + full pipeline with a scripted LLM
e2e/                          # live E2E: demo target repo, fixture (instance + alarm), runner
.github/workflows/            # ci.yml (every push) and deploy-and-e2e.yml (manual)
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
| `GITHUB_API_URL` | `https://api.github.com` by default; for GitHub Enterprise Server use `https://<host>/api/v3` |
| `REPO_TAG_KEY`, `PROJECT_KEY_TAG_KEY`, `PROJECT_REPO_TABLE` | Repo resolution knobs |

## Testing

There are three levels. Run them in order: each one needs more setup than
the last, and each catches problems the previous one can't.

| Level | What it proves | Needs | Time |
|---|---|---|---|
| 1. Offline suite (`make test`) | All the wiring: agents-as-tools, tool schemas, real git clone/branch/push, PR API call, SNS, RITM notes, the guardrails above | Nothing (no AWS, no Bedrock, no GitHub) | ~15 s |
| 2. Local container (`make run-local`) | The container starts and the real models do sensible triage/remediation | AWS credentials with Bedrock access | minutes |
| 3. Live E2E (`e2e/`) | The whole deployed system: alarm → EventBridge → Lambda → AgentCore → PR | A deployed stack | ~10–20 min |

### 1. Offline suite

```bash
make setup
make test
```

`tests/test_pipeline_offline.py` runs the **real** orchestrator and
specialist agents with **real** tools. AWS is mocked with moto, the "remote"
repo is a local bare git repo seeded from `e2e/demo-service`, the GitHub and
ServiceNow APIs are mocked, and the LLM is replaced by a scripted model
(`tests/fakes.py`). The scripted model makes the same tool calls a good model
would, so the scenarios check what the *system* does with them:

- alarm → triage → fix pushed to `auto-remediation/...` → PR opened → SNS sent, and `main` untouched
- triage says "no code change" → no remediation, status `triaged_no_action`
- the model *claims* it made a change without pushing → no PR, `changes_made=false`
- RITM enabled → ticket created and a work note after every stage

CI (`.github/workflows/ci.yml`) runs this on every push, plus `terraform validate`
and an arm64 image build with a container smoke test.

### 2. Local container, real models

```bash
export AWS_REGION=us-east-1 GIT_TOKEN_SECRET_ID=arn:aws:secretsmanager:...:secret:git-token
make run-local          # terminal 1
make invoke-local       # terminal 2: sends tests/sample_ebs_alarm_payload.json with "sync": true
```

Point `resource_id` in the sample payload at a real EC2 instance tagged
`Repo=<your demo repo URL>`. Leave `SNOW_*` unset to skip ServiceNow, and
`SNS_TOPIC_ARN` unset to skip SNS. `python tests/local_invoke.py` does the
same in-process, without Docker.

### 3. Live E2E

See [`e2e/README.md`](e2e/README.md). In short: push the demo service to a
test repo, deploy the stack, deploy the fixture (one tagged `t4g.nano` and an
alarm), then:

```bash
python e2e/run_live_e2e.py --alarm-name sre-e2e-demo-service-disk-utilization-high \
  --repo you/sre-agent-demo-service --runtime-id $(terraform -chdir=terraform output -raw agent_runtime_id) --close-pr
```

It forces the alarm into ALARM, waits for the runtime's `CASE_OUTCOME` log
line and the PR, then checks that the PR actually adds log rotation to
`app/logging_config.py`, contains no build artifacts, targets `main` and
carries the review footer. It exits 0 on pass and 1 on fail. The
`deploy-and-e2e.yml` workflow does all of this from GitHub Actions.

## Before running it for real

1. **Bedrock model IDs.** The defaults in `config.py`/`variables.tf` are
   examples. Check which IDs your account can use with
   `aws bedrock list-inference-profiles`, and enable model access in the
   Bedrock console.
2. **PR provider.** `tools/pull_request.py` implements GitHub and GitHub
   Enterprise. Add GitLab/Bitbucket/CodeCommit there if your `Repo` tags point
   elsewhere.
3. **`shell` can still write files.** The guards above stop it from pushing or
   reading the token, but it runs inside the AgentCore session container. Keep
   the execution role read-only (as in `iam.tf`), and keep human review
   mandatory on remediation PRs (branch protection on `main`).
4. **Secrets.** The git token secret (and ServiceNow secret, if used) must
   exist in Secrets Manager before deploy. Use a fine-grained token limited to
   the repos the agent may fix, with `contents` and `pull_requests` write.
5. **Scope.** Set `cloudwatch_alarm_name_prefix` so only alarms you've opted in
   trigger the agent.

## Deploy

```bash
# 1. Create the ECR repo, then build & push the image (must be linux/arm64)
cd terraform && terraform init
terraform apply -target=aws_ecr_repository.orchestrator -var="git_token_secret_arn=arn:aws:secretsmanager:...:secret:git-token"
REPO=$(terraform output -raw ecr_repository_url); cd ..
aws ecr get-login-password | docker login --username AWS --password-stdin ${REPO%%/*}
docker buildx build --platform linux/arm64 -t $REPO:v1 --push .

# 2. Deploy everything
cd terraform
terraform apply \
  -var="image_tag=v1" \
  -var="git_token_secret_arn=arn:aws:secretsmanager:...:secret:git-token" \
  -var="cloudwatch_alarm_name_prefix=sre-e2e-"
# optional ServiceNow: -var="snow_instance_url=https://yourco.service-now.com" -var="snow_auth_secret_arn=..."
```

RITM integration is opt-in: with `snow_instance_url`/`snow_auth_secret_arn`
unset, the orchestrator never sees the RITM tools and reports `ritm_number`
as `"N/A"`.
