data "archive_file" "lambda_trigger" {
  type        = "zip"
  source_file = "${path.module}/../lambda/handler.py"
  output_path = "${path.module}/build/lambda_trigger.zip"
}

resource "aws_lambda_function" "trigger" {
  function_name = "${var.project_name}-trigger"
  role          = aws_iam_role.lambda_trigger.arn
  handler       = "handler.handler"
  runtime       = "python3.12"
  # The runtime accepts the case and works in the background, so this only waits
  # for the hand-off (cold start of the runtime session included).
  timeout          = 120
  filename         = data.archive_file.lambda_trigger.output_path
  source_code_hash = data.archive_file.lambda_trigger.output_base64sha256

  environment {
    variables = {
      AGENT_RUNTIME_ARN       = aws_bedrockagentcore_agent_runtime.orchestrator.agent_runtime_arn
      AGENT_RUNTIME_QUALIFIER = "DEFAULT"
    }
  }

  tags = var.tags
}

resource "aws_lambda_permission" "allow_eventbridge" {
  statement_id  = "AllowEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.trigger.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.alarm_state_change.arn
}

# EventBridge invokes Lambda asynchronously. Retries reuse the same EventBridge
# event id -> same runtime session id, and the runtime ignores the duplicate.
resource "aws_lambda_function_event_invoke_config" "trigger" {
  function_name                = aws_lambda_function.trigger.function_name
  maximum_retry_attempts       = 2
  maximum_event_age_in_seconds = 3600
}
