output "ecr_repository_url" {
  value = aws_ecr_repository.orchestrator.repository_url
}

output "agent_runtime_arn" {
  value = aws_bedrockagentcore_agent_runtime.orchestrator.agent_runtime_arn
}

output "lambda_function_name" {
  value = aws_lambda_function.trigger.function_name
}

output "sns_topic_arn" {
  value = aws_sns_topic.ops_alerts.arn
}

output "agent_runtime_id" {
  description = "Used by e2e/run_live_e2e.py to find the runtime's CloudWatch log group."
  value       = aws_bedrockagentcore_agent_runtime.orchestrator.agent_runtime_id
}
