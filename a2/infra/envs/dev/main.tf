# The dev environment. Dev and prod call the same modules; only the
# settings in this file differ.
locals {
  environment        = "dev"
  cidr_block         = "10.40.0.0/16"
  log_retention_days = 14
  # Created by the foundation stack (its repository_name output). The foundation
  # state is local to its owner, so environments look it up by name here once.
  image_repository_name = "movemint-pipelines"
  # The foundation's backup vault (its backup_vault_name output), looked up the same way.
  backup_vault_name     = "movemint-backups"
  backup_retention_days = 14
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
  source       = "../../modules/storage"
  environment  = local.environment
  bucket_names = var.data_bucket_names
}

data "aws_backup_vault" "data" {
  name = local.backup_vault_name
}

# Daily AWS Backup snapshots of both data buckets into the foundation vault.
module "backup" {
  source         = "../../modules/backup"
  environment    = local.environment
  vault_name     = data.aws_backup_vault.data.name
  bucket_arns    = values(module.storage.bucket_arns)
  retention_days = local.backup_retention_days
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
  # On 1 vCPU, the full YouTube manifest and KINECAL (~40 min to fetch and map) both
  # outgrow 20 minutes, and verify redoes that work; the execution must fit two attempts.
  stage_timeout_seconds     = { process = 3600, verify = 3600, record = 600 }
  execution_timeout_seconds = 16200
}

# Gold, frontend and training each get their own state machine from the same module and
# image. Each may write only its own runs (gold-*, frontend-*, train-*).
module "pipeline_workflows" {
  for_each = var.workflow_image == null ? {} : {
    gold     = "gold-"
    frontend = "frontend-"
    training = "train-"
  }
  source             = "../../modules/workflow"
  environment        = local.environment
  name               = each.key
  log_name           = each.key
  datasets           = [each.key]
  run_prefix         = each.value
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

# Runs silver → gold → training in the cloud, so a chain doesn't depend on the laptop.
module "chain" {
  count             = var.workflow_image == null ? 0 : 1
  source            = "../../modules/chain"
  environment       = local.environment
  image             = var.workflow_image
  image_repository  = local.image_repository
  cluster_arn       = module.clinical_compute.cluster_arn
  subnet_ids        = module.network.subnet_ids
  security_group_id = module.network.security_group_id
  raw_bucket        = module.storage.bucket_names["raw"]
  cleaned_bucket    = module.storage.bucket_names["cleaned"]
  workflows = {
    silver   = module.workflow[0].state_machine_arn
    gold     = module.pipeline_workflows["gold"].state_machine_arn
    training = module.pipeline_workflows["training"].state_machine_arn
  }
  log_retention_days = local.log_retention_days
  alert_emails       = var.alert_emails
}
