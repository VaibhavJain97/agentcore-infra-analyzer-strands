data "aws_caller_identity" "current" {}

# ---------------------------------------------------------------------------
# AgentCore Runtime execution role
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "agentcore_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["bedrock-agentcore.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "agentcore_execution" {
  name               = "${var.project_name}-agentcore-execution"
  assume_role_policy = data.aws_iam_policy_document.agentcore_trust.json
  tags               = var.tags
}

data "aws_iam_policy_document" "agentcore_execution" {
  statement {
    sid       = "BedrockModelInvoke"
    actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = ["*"]
  }

  statement {
    sid = "ReadOnlyTriageAws"
    # Matches the services tools/aws_readonly.py allows. That tool also blocks
    # non-read operations in code; this is the second, independent layer.
    actions = [
      "cloudwatch:DescribeAlarms",
      "cloudwatch:DescribeAlarmHistory",
      "cloudwatch:GetMetricStatistics",
      "cloudwatch:GetMetricData",
      "cloudwatch:ListMetrics",
      "ec2:DescribeInstances",
      "ec2:DescribeInstanceStatus",
      "ec2:DescribeVolumes",
      "ec2:DescribeVolumeStatus",
      "ec2:DescribeTags",
      "rds:DescribeDBInstances",
      "rds:DescribeEvents",
      "logs:DescribeLogGroups",
      "logs:DescribeLogStreams",
      "logs:FilterLogEvents",
      "logs:StartQuery",
      "logs:GetQueryResults",
      "autoscaling:DescribeAutoScalingGroups",
      "autoscaling:DescribeScalingActivities",
      "elasticloadbalancing:DescribeTargetHealth",
      "elasticloadbalancing:DescribeTargetGroups",
      "ecs:DescribeServices",
      "ecs:DescribeTasks",
      "ecs:ListTasks",
    ]
    resources = ["*"]
  }

  statement {
    sid       = "Secrets"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = compact([var.snow_auth_secret_arn, var.git_token_secret_arn])
  }

  statement {
    sid       = "Sns"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.ops_alerts.arn]
  }

  dynamic "statement" {
    for_each = var.project_repo_table_name != "" ? [1] : []
    content {
      sid       = "ProjectRepoLookup"
      actions   = ["dynamodb:GetItem"]
      resources = ["arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${var.project_repo_table_name}"]
    }
  }

  statement {
    sid = "Logging"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["*"]
  }

  statement {
    sid = "EcrPull"
    actions = [
      "ecr:GetAuthorizationToken",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "agentcore_execution" {
  name   = "${var.project_name}-agentcore-execution"
  role   = aws_iam_role.agentcore_execution.id
  policy = data.aws_iam_policy_document.agentcore_execution.json
}

# ---------------------------------------------------------------------------
# Lambda trigger role
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_trigger" {
  name               = "${var.project_name}-lambda-trigger"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
  tags               = var.tags
}

resource "aws_iam_role_policy_attachment" "lambda_basic_logs" {
  role       = aws_iam_role.lambda_trigger.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "lambda_invoke_agentcore" {
  statement {
    sid       = "InvokeAgentRuntime"
    actions   = ["bedrock-agentcore:InvokeAgentRuntime"]
    resources = [aws_bedrockagentcore_agent_runtime.orchestrator.agent_runtime_arn]
  }
}

resource "aws_iam_role_policy" "lambda_invoke_agentcore" {
  name   = "${var.project_name}-lambda-invoke-agentcore"
  role   = aws_iam_role.lambda_trigger.id
  policy = data.aws_iam_policy_document.lambda_invoke_agentcore.json
}
