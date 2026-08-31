terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      # aws_bedrockagentcore_agent_runtime is very new - pin to a version you've
      # actually verified has it (run `terraform providers schema -json | grep
      # bedrockagentcore` after `terraform init` to confirm before first apply).
      version = ">= 5.70.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
