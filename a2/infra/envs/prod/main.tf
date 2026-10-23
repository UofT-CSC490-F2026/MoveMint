terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "aws_region" {
  description = "AWS region for this environment."
  type        = string
  default     = "ca-central-1"
}

provider "aws" {
  region = var.aws_region
}

module "storage" {
  source      = "../../modules/storage"
  environment = "prod"
}

output "bucket_names" {
  value = module.storage.bucket_names
}

output "bucket_arns" {
  value = module.storage.bucket_arns
}

output "bucket_uris" {
  value = module.storage.bucket_uris
}

