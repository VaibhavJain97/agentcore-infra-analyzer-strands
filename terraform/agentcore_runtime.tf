# ---------------------------------------------------------------------------
# NOTE ON THIS RESOURCE
# ---------------------------------------------------------------------------
# aws_bedrockagentcore_agent_runtime is a brand-new resource (Bedrock AgentCore
# only went GA in 2025). Its argument names below are my best reconstruction
# of the CreateAgentRuntime API shape, but I could not reach the Terraform
# Registry / AWS docs from this sandbox to confirm the exact HCL against the
# provider version you'll actually use. Before `terraform apply`:
#
#   terraform init
#   terraform providers schema -json | jq '.provider_schemas
#     ."registry.terraform.io/hashicorp/aws".resource_schemas
#     ."aws_bedrockagentcore_agent_runtime"'
#
# ...and adjust block/argument names to match. If your pinned aws provider
# version doesn't have this resource at all yet, use the `awscc` provider's
# `awscc_bedrockagentcore_runtime` instead (it tracks the CloudFormation
# schema and tends to land new services faster), or fall back to a
# `null_resource` + `aws cli` / `awscurl` local-exec as a stopgap.
# ---------------------------------------------------------------------------

resource "aws_bedrockagentcore_agent_runtime" "orchestrator" {
  agent_runtime_name = replace(var.project_name, "-", "_")
  description         = "SRE orchestrator: triage -> remediation -> PR, Strands agents on AgentCore Runtime"
  role_arn            = aws_iam_role.agentcore_execution.arn

  agent_runtime_artifact {
    container_configuration {
      container_uri = "${aws_ecr_repository.orchestrator.repository_url}:${var.image_tag}"
    }
  }

  network_configuration {
    network_mode = "PUBLIC"
  }

  protocol_configuration {
    server_protocol = "HTTP"
  }

  environment_variables = {
    AWS_REGION               = var.aws_region
    ORCHESTRATOR_MODEL_ID    = var.orchestrator_model_id
    TRIAGE_MODEL_ID           = var.triage_model_id
    REMEDIATION_MODEL_ID     = var.remediation_model_id
    PR_AGENT_MODEL_ID         = var.pr_agent_model_id
    SNOW_INSTANCE_URL         = var.snow_instance_url
    SNOW_AUTH_SECRET_ID       = var.snow_auth_secret_arn
    SNS_TOPIC_ARN             = aws_sns_topic.ops_alerts.arn
    GIT_PROVIDER               = var.git_provider
    GIT_TOKEN_SECRET_ID       = var.git_token_secret_arn
    GIT_DEFAULT_BASE_BRANCH   = var.git_default_base_branch
    PROJECT_REPO_TABLE         = var.project_repo_table_name
  }

  tags = var.tags

  depends_on = [aws_iam_role_policy.agentcore_execution]
}
