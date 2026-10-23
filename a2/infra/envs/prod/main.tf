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
  default     = "us-east-2"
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



variable "container_image" {
  description = "Tested clinical release pinned as ECR repository@sha256 digest; null until first image is published."
  type        = string
  default     = null
}

module "network" {
  source      = "../../modules/network"
  environment = "prod"
  cidr_block  = "10.41.0.0/16"
}

module "clinical_compute" {
  source             = "../../modules/clinical_compute"
  environment        = "prod"
  raw_bucket_arn     = module.storage.bucket_arns["raw"]
  cleaned_bucket_arn = module.storage.bucket_arns["cleaned"]
  container_image    = var.container_image
  memory_mib         = 2048
  log_retention_days = 30
}

output "clinical_task" {
  description = "Launch settings for a one-off clinical Fargate task."
  value = {
    region              = var.aws_region
    cluster_arn         = module.clinical_compute.cluster_arn
    task_definition_arn = module.clinical_compute.task_definition_arn
    subnet_ids          = module.network.subnet_ids
    security_group_id   = module.network.security_group_id
    assign_public_ip    = "ENABLED"
    log_group           = module.clinical_compute.log_group
    image               = module.clinical_compute.image
  }
}
