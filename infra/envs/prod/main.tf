# The prod environment. Dev and prod call the same modules; only the
# settings in this file differ.
locals {
  environment        = "prod"
  cidr_block         = "10.41.0.0/16"
  log_retention_days = 30
  # Created by the foundation stack (its repository_name output). The foundation
  # state is local to its owner, so environments look it up by name here once.
  image_repository_name = "movemint-pipelines"
  # The foundation's backup vault (its backup_vault_name output), looked up the same way.
  backup_vault_name     = "movemint-backups"
  backup_retention_days = 35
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

# The cluster came from the retired A2 clinical-only module; keep the same cluster.
moved {
  from = module.clinical_compute.aws_ecs_cluster.pipeline
  to   = module.network.aws_ecs_cluster.pipeline
}

# Created once a workflow image is published and pinned in workflow.auto.tfvars.
module "workflow" {
  count              = var.workflow_image == null ? 0 : 1
  source             = "../../modules/workflow"
  environment        = local.environment
  image              = var.workflow_image
  image_repository   = local.image_repository
  cluster_arn        = module.network.cluster_arn
  subnet_ids         = module.network.subnet_ids
  security_group_id  = module.network.security_group_id
  raw_bucket         = module.storage.bucket_names["raw"]
  cleaned_bucket     = module.storage.bucket_names["cleaned"]
  log_retention_days = local.log_retention_days
  alert_emails       = var.alert_emails
  # REHAB24 processes full 1080p recordings from both cameras; retain enough
  # memory for canonical tables and execution time for two complete attempts.
  task_memory_mib           = 8192
  stage_timeout_seconds     = { process = 14400, verify = 3600, record = 600 }
  execution_timeout_seconds = 37800
}

# Gold, frontend and training each get their own state machine from the same module and
# image. Each may write only its own runs (gold-*, frontend-*, train-*).
module "pipeline_workflows" {
  for_each = var.workflow_image == null ? {} : {
    gold          = "gold-"
    frontend      = "frontend-"
    training      = "train-"
    exercise_gold = "exercise-gold-"
  }
  source             = "../../modules/workflow"
  environment        = local.environment
  name               = each.key
  log_name           = each.key
  datasets           = [each.key]
  task_memory_mib    = each.key == "exercise_gold" ? 8192 : 4096
  run_prefix         = each.value
  image              = var.workflow_image
  image_repository   = local.image_repository
  cluster_arn        = module.network.cluster_arn
  subnet_ids         = module.network.subnet_ids
  security_group_id  = module.network.security_group_id
  raw_bucket         = module.storage.bucket_names["raw"]
  cleaned_bucket     = module.storage.bucket_names["cleaned"]
  log_retention_days = local.log_retention_days
  alert_emails       = each.key == "exercise_gold" ? [] : var.alert_emails
}

# Runs silver → gold → training in the cloud, so a chain doesn't depend on the laptop.
module "chain" {
  count             = var.workflow_image == null ? 0 : 1
  source            = "../../modules/chain"
  environment       = local.environment
  image             = var.workflow_image
  image_repository  = local.image_repository
  cluster_arn       = module.network.cluster_arn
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

# The demo web app (API host, database, sign-in, email, CloudFront). Created once an API image is
# published and pinned in api.auto.tfvars; see infra/DEPLOYMENT.md for release and teardown.
module "app" {
  count                 = var.api_image == null ? 0 : 1
  source                = "../../modules/app"
  environment           = local.environment
  vpc_id                = module.network.vpc_id
  cidr_block            = local.cidr_block
  public_subnet_id      = module.network.subnet_ids[0]
  image                 = var.api_image
  image_repository_arn  = local.image_repository.arn
  ses_emails            = var.app_ses_emails
  open_sign_up          = var.app_open_sign_up
  offer_free_accounts   = var.app_offer_free_accounts
  backup_vault_name     = data.aws_backup_vault.data.name
  teardown              = var.app_teardown
  final_snapshot_name   = var.app_final_snapshot_name
  restore_db_snapshot   = var.app_restore_db_snapshot
  restore_data_snapshot = var.app_restore_data_snapshot
  log_retention_days    = local.log_retention_days
  backup_retention_days = 14
}
