# Live E2E fixture: one tiny tagged EC2 instance and a disk-utilization alarm on
# it. The instance never needs real disk pressure - run_live_e2e.py forces the
# alarm into ALARM with `set-alarm-state`. The instance only has to exist so the
# triage agent has something real to inspect and the repo resolver can read its
# Repo/ProjectKey tags.
#
# Cost: one t4g.nano (~$0.10/day). `terraform destroy` when you're done.

terraform {
  required_version = ">= 1.7.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.75.0, < 7.0.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "demo_repo_url" {
  description = "https clone URL of your copy of e2e/demo-service, e.g. https://github.com/you/sre-agent-demo-service.git"
  type        = string
}

variable "alarm_name_prefix" {
  description = "Must match the main stack's cloudwatch_alarm_name_prefix if you set one."
  type        = string
  default     = "sre-e2e-"
}

data "aws_ssm_parameter" "al2023_arm" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_instance" "demo" {
  ami           = data.aws_ssm_parameter.al2023_arm.value
  instance_type = "t4g.nano"

  metadata_options {
    http_tokens = "required"
  }

  tags = {
    Name       = "sre-agent-e2e-demo-service"
    Repo       = var.demo_repo_url
    ProjectKey = "demo-service"
    Purpose    = "sre-agent-e2e"
  }
}

resource "aws_cloudwatch_metric_alarm" "disk" {
  alarm_name          = "${var.alarm_name_prefix}demo-service-disk-utilization-high"
  alarm_description   = "Root volume disk utilization above 90% (CloudWatch Agent disk_used_percent). E2E fixture."
  namespace           = "CWAgent"
  metric_name         = "disk_used_percent"
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 1
  threshold           = 90
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions = {
    InstanceId = aws_instance.demo.id
    path       = "/"
  }
}

output "alarm_name" {
  value = aws_cloudwatch_metric_alarm.disk.alarm_name
}

output "instance_id" {
  value = aws_instance.demo.id
}
