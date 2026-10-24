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
variable "budget_emails" {
  description = "Addresses emailed at 80% of actual and 100% of forecast monthly spend."
  type        = list(string)
  default     = []
}

variable "monthly_budget_usd" {
  description = "Monthly AWS spend limit for the whole account, in US dollars."
  type        = number
  default     = 25
}

module "foundation" {
  source             = "../modules/foundation"
  budget_emails      = var.budget_emails
  monthly_budget_usd = var.monthly_budget_usd
}

output "state_bucket" { value = module.foundation.state_bucket }
output "recovery_bucket" { value = module.foundation.recovery_bucket }
output "backup_vault_name" { value = module.foundation.backup_vault_name }
output "repository_name" { value = module.foundation.repository_name }
output "repository_url" { value = module.foundation.repository_url }
output "repository_arn" { value = module.foundation.repository_arn }
output "region" { value = var.aws_region }
