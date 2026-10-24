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
  default_tags {
    tags = {
      Project     = "MoveMint"
      Environment = "prod"
      ManagedBy   = "Terraform"
    }
  }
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

variable "workflow_image" {
  description = "Immutable multi-stage clinical/YouTube worker image, deployed separately from the step-2 clinical image."
  type        = string
  default     = null
  validation {
    condition     = var.workflow_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.workflow_image))
    error_message = "Pin workflow_image by SHA-256 digest."
  }
}

variable "alert_emails" {
  description = "Addresses emailed when a workflow execution fails, times out, or is aborted."
  type        = list(string)
  default     = []
}

module "workflow" {
  count              = var.workflow_image == null ? 0 : 1
  source             = "../../modules/workflow"
  environment        = "prod"
  image              = var.workflow_image
  cluster_arn        = module.clinical_compute.cluster_arn
  subnet_ids         = module.network.subnet_ids
  security_group_id  = module.network.security_group_id
  raw_bucket         = module.storage.bucket_names["raw"]
  cleaned_bucket     = module.storage.bucket_names["cleaned"]
  log_retention_days = 30
  alert_emails       = var.alert_emails
}

output "workflow" {
  value = {
    region            = var.aws_region
    state_machine_arn = try(module.workflow[0].state_machine_arn, null)
    log_group         = try(module.workflow[0].log_group, null)
    image             = var.workflow_image
    alerts_topic_arn  = try(module.workflow[0].alerts_topic_arn, null)
  }
}
