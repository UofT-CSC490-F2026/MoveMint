terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "aws_region" {
  description = "Region of the independent state, recovery, and image resources."
  type        = string
  default     = "us-east-2"
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project   = "MoveMint"
      Scope     = "foundation"
      ManagedBy = "Terraform"
    }
  }
}
module "foundation" { source = "../modules/foundation" }

output "state_bucket" { value = module.foundation.state_bucket }
output "recovery_bucket" { value = module.foundation.recovery_bucket }
output "repository_url" { value = module.foundation.repository_url }
output "repository_arn" { value = module.foundation.repository_arn }
output "region" { value = var.aws_region }
