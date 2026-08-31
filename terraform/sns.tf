resource "aws_sns_topic" "ops_alerts" {
  name = "${var.project_name}-ops-alerts"
  tags = var.tags
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.sns_alert_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.ops_alerts.arn
  protocol  = "email"
  endpoint  = var.sns_alert_email
}
