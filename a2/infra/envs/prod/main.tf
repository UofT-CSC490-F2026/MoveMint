# The prod environment. Dev and prod call the same modules; only the
# settings in this file differ.
locals {
  environment        = "prod"
  cidr_block         = "10.41.0.0/16"
  log_retention_days = 30
  # Created by the foundation stack (its repository_name output). The foundation
  # state is local to its owner, so environments look it up by name here once.
  image_repository_name = "movemint-pipelines"
}

data "aws_ecr_repository" "pipeline" {
  name = local.image_repository_name
}

locals {
  image_repository = {
    arn = data.aws_ecr_repository.pipeline.arn
    url = data.aws_ecr_repository.pipeline.repository_url
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project     = "MoveMint"
      Environment = local.environment
      ManagedBy   = "Terraform"
    }
  }
}

module "storage" {
  source      = "../../modules/storage"
  environment = local.environment
}

module "network" {
  source      = "../../modules/network"
  environment = local.environment
  cidr_block  = local.cidr_block
}

module "clinical_compute" {
  source             = "../../modules/clinical_compute"
  environment        = local.environment
  raw_bucket_arn     = module.storage.bucket_arns["raw"]
  cleaned_bucket_arn = module.storage.bucket_arns["cleaned"]
  container_image    = var.container_image
  image_repository   = local.image_repository
  memory_mib         = 2048
  log_retention_days = local.log_retention_days
}

# Created once a workflow image is published and pinned in workflow.auto.tfvars.
module "workflow" {
  count              = var.workflow_image == null ? 0 : 1
  source             = "../../modules/workflow"
  environment        = local.environment
  image              = var.workflow_image
  image_repository   = local.image_repository
  cluster_arn        = module.clinical_compute.cluster_arn
  subnet_ids         = module.network.subnet_ids
  security_group_id  = module.network.security_group_id
  raw_bucket         = module.storage.bucket_names["raw"]
  cleaned_bucket     = module.storage.bucket_names["cleaned"]
  log_retention_days = local.log_retention_days
  alert_emails       = var.alert_emails
}
