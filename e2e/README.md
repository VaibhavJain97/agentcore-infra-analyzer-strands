# Live end-to-end test

Proves the deployed system works: a real CloudWatch alarm goes through
EventBridge, Lambda and the AgentCore Runtime, the agents investigate with
Bedrock, and a PR fixing the bug appears on a real GitHub repo.

## What's here

| Path | What it is |
|---|---|
| `demo-service/` | The target repo. One planted bug: the app logs to a `FileHandler` that never rotates, so the disk fills up. |
| `push_demo_repo.sh` | Pushes `demo-service/` to your test repo and resets `main` to the buggy baseline. |
| `fixture/` | Terraform for one tagged `t4g.nano` instance plus a disk-utilization alarm on it. |
| `run_live_e2e.py` | Fires the alarm, waits for the outcome and the PR, checks the PR, and exits 0 on pass or 1 on fail. |

## Steps (manual)

1. **Create an empty GitHub repo** for the test, e.g. `you/sre-agent-demo-service`,
   and push the baseline:

   ```bash
   e2e/push_demo_repo.sh https://github.com/you/sre-agent-demo-service.git
   ```

2. **Store a GitHub token for the agent** in Secrets Manager. Use a
   fine-grained token scoped to that one repo, with Contents and Pull requests
   set to read/write:

   ```bash
   aws secretsmanager create-secret --name sre-agent/git-token --secret-string '{"token":"github_pat_..."}'
   ```

3. **Deploy the stack.** See "Deploy" in the main README. Use
   `-var="cloudwatch_alarm_name_prefix=sre-e2e-"` so only the test alarm
   triggers it.

4. **Deploy the fixture:**

   ```bash
   cd e2e/fixture
   terraform init
   terraform apply -var="demo_repo_url=https://github.com/you/sre-agent-demo-service.git"
   ```

5. **Run the test:**

   ```bash
   export GITHUB_TOKEN=github_pat_...   # same token is fine
   python e2e/run_live_e2e.py \
     --alarm-name "$(terraform -chdir=e2e/fixture output -raw alarm_name)" \
     --repo you/sre-agent-demo-service \
     --runtime-id "$(terraform -chdir=terraform output -raw agent_runtime_id)" \
     --close-pr
   ```

   Leave off `--close-pr` if you want to read the PR the agent wrote.

6. **Clean up** when you're finished: `terraform -chdir=e2e/fixture destroy`.

## Steps (GitHub Actions)

`.github/workflows/deploy-and-e2e.yml` does steps 1 and 3–5 on demand. The
setup it needs is listed at the top of that file: an OIDC role, a state bucket,
the token secret ARN and the demo repo name.

## When it fails

- **No `CASE_OUTCOME`:** check the Lambda's log group
  (`/aws/lambda/sre-infra-analyzer-trigger`) for the invoke, then the runtime's
  (`/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT`) for `CASE_FAILED`
  and a stack trace. Bedrock model access and IDs are the usual cause.
- **Status `triaged_no_action`:** the triage model decided the fix wasn't a
  code change. Read its `root_cause` in the output. The planted bug is meant
  to be unambiguous, so repeated misses point to a prompt or model problem.
- **Status `failed` with no repo:** the instance's `Repo` tag is missing or
  wrong.
- **PR exists but the checks fail:** the script prints exactly which check
  failed (wrong file, no rotation, build artifacts, missing footer).
