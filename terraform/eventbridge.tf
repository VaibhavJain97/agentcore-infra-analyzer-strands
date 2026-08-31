resource "aws_cloudwatch_event_rule" "alarm_state_change" {
  name        = "${var.project_name}-alarm-state-change"
  description = "Routes CloudWatch alarm ALARM-state changes to the SRE orchestrator trigger"

  event_pattern = jsonencode({
    source      = ["aws.cloudwatch"]
    detail-type = ["CloudWatch Alarm State Change"]
    detail = {
      state = { value = ["ALARM"] }
      # Narrow further once you have specific alarms wired up, e.g.:
      # alarmName = [{ prefix = var.cloudwatch_alarm_name_prefix }]
    }
  })

  tags = var.tags
}

resource "aws_cloudwatch_event_target" "trigger_lambda" {
  rule      = aws_cloudwatch_event_rule.alarm_state_change.name
  target_id = "${var.project_name}-trigger-lambda"
  arn       = aws_lambda_function.trigger.arn
}
