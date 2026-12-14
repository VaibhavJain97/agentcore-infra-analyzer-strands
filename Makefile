# Common tasks. `make help` lists them.
PY ?= python3
REGION ?= us-east-1

.PHONY: help setup lint test tf-validate image run-local invoke-local e2e

help:
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

setup: ## Create .venv and install runtime + dev dependencies
	$(PY) -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt

lint: ## ruff
	.venv/bin/ruff check src lambda tests e2e

test: ## Offline test suite (no AWS, no Bedrock, no GitHub needed)
	.venv/bin/pytest -q

tf-validate: ## terraform fmt + validate for the stack and the E2E fixture
	terraform fmt -check -recursive terraform e2e/fixture
	terraform -chdir=terraform init -backend=false -input=false >/dev/null && terraform -chdir=terraform validate
	terraform -chdir=e2e/fixture init -backend=false -input=false >/dev/null && terraform -chdir=e2e/fixture validate

image: ## Build the container natively for local runs
	docker build -t sre-orchestrator:local .

run-local: image ## Run the container on :8080 with your AWS credentials (real Bedrock calls)
	docker run --rm -p 8080:8080 -e AWS_REGION=$(REGION) -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
	  -e GIT_TOKEN_SECRET_ID -e SNS_TOPIC_ARN sre-orchestrator:local

invoke-local: ## POST the sample alarm to the local container and wait for the result
	jq '. + {sync: true}' tests/sample_ebs_alarm_payload.json | \
	  curl -s -X POST localhost:8080/invocations -H 'Content-Type: application/json' -d @- | jq .

e2e: ## Live E2E against a deployed stack: make e2e ALARM=... REPO=owner/name RUNTIME_ID=...
	$(PY) e2e/run_live_e2e.py --alarm-name $(ALARM) --repo $(REPO) --runtime-id $(RUNTIME_ID) --region $(REGION) --close-pr
