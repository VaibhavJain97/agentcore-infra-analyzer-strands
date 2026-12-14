terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # Validated (terraform validate) against 6.75.0, which has
      # aws_bedrockagentcore_agent_runtime with the arguments used here.
      version = ">= 6.75.0, < 7.0.0"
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
