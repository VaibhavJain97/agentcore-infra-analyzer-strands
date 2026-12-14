variable "project_name" {
  type    = string
  default = "sre-infra-analyzer"
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "image_tag" {
  description = "Tag of the image already pushed to ECR by your CI pipeline before `terraform apply`."
  type        = string
  default     = "latest"
}

variable "orchestrator_model_id" {
  type    = string
  default = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
}

variable "triage_model_id" {
  type    = string
  default = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
}

variable "remediation_model_id" {
  type    = string
  default = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
}

variable "pr_agent_model_id" {
  type    = string
  default = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
}

variable "snow_instance_url" {
  description = "Leave empty to disable RITM integration entirely (e.g. for local/dev testing) - the orchestrator skips all RITM steps when unset."
  type        = string
  default     = ""
}

variable "snow_auth_secret_arn" {
  description = "Secrets Manager secret ARN containing {\"username\",\"password\"} or {\"token\"} for ServiceNow. Leave empty along with snow_instance_url to disable RITM."
  type        = string
  default     = ""
}

variable "git_provider" {
  type    = string
  default = "github"
}

variable "git_token_secret_arn" {
  description = "Secrets Manager secret ARN containing {\"token\": \"...\"} for the git provider."
  type        = string
}

variable "github_api_url" {
  description = "GitHub API base URL. For GitHub Enterprise Server use https://<host>/api/v3."
  type        = string
  default     = "https://api.github.com"
}

variable "git_default_base_branch" {
  type    = string
  default = "main"
}

variable "project_repo_table_name" {
  description = "Optional DynamoDB table name mapping project_key -> repo_url. Leave empty to skip."
  type        = string
  default     = ""
}

variable "sns_alert_email" {
  description = "Optional email to subscribe to the ops SNS topic."
  type        = string
  default     = ""
}

variable "cloudwatch_alarm_name_prefix" {
  description = "Only alarms whose name starts with this prefix trigger the pipeline. Empty = all alarms."
  type        = string
  default     = ""
}

variable "tags" {
  type    = map(string)
  default = {}
}
