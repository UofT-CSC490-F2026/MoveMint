output "bucket_names" {
  description = "Raw and cleaned bucket names; scripts read these instead of guessing."
  value       = module.storage.bucket_names
}

output "bucket_arns" {
  description = "Raw and cleaned bucket ARNs."
  value       = module.storage.bucket_arns
}

output "bucket_uris" {
  description = "Raw and cleaned bucket S3 URIs."
  value       = module.storage.bucket_uris
}

output "task_network" {
  description = "Cluster and network settings for running a one-off Fargate task."
  value = {
    region            = var.aws_region
    cluster_arn       = module.network.cluster_arn
    subnet_ids        = module.network.subnet_ids
    security_group_id = module.network.security_group_id
    assign_public_ip  = "ENABLED"
  }
}

output "workflow" {
  description = "Settings the workflow CLI uses to start and inspect executions."
  value = {
    region            = var.aws_region
    state_machine_arn = try(module.workflow[0].state_machine_arn, null)
    log_group         = try(module.workflow[0].log_group, null)
    image             = var.workflow_image
    alerts_topic_arn  = try(module.workflow[0].alerts_topic_arn, null)
  }
}

output "pipeline_workflows" {
  description = "Settings the workflow CLI uses to start gold, frontend and training executions, by dataset."
  value = {
    for dataset, workflow in module.pipeline_workflows : dataset => {
      region            = var.aws_region
      state_machine_arn = workflow.state_machine_arn
      log_group         = workflow.log_group
      image             = var.workflow_image
      alerts_topic_arn  = workflow.alerts_topic_arn
    }
  }
}

output "chain_workflow" {
  description = "Settings the workflow CLI uses to start silver → gold → training chains."
  value = {
    region            = var.aws_region
    state_machine_arn = try(module.chain[0].state_machine_arn, null)
    log_group         = try(module.chain[0].log_group, null)
    alerts_topic_arn  = try(module.chain[0].alerts_topic_arn, null)
  }
}

output "app" {
  description = "The demo web app: URL, CloudFront, site bucket, host, logs and Cognito IDs (null until api_image is set)."
  value = try({
    url               = module.app[0].url
    distribution_id   = module.app[0].distribution_id
    site_bucket       = module.app[0].site_bucket
    instance_id       = module.app[0].instance_id
    log_group         = module.app[0].log_group
    cognito           = module.app[0].cognito
    database_endpoint = module.app[0].database_endpoint
  }, null)
}

output "ci_plan_role_arn" {
  description = "The read-only plan role (ci.tf); set it as the prod-plan environment secret AWS_PLAN_ROLE_ARN."
  value       = var.ci_plan_repository == null ? null : aws_iam_role.ci_plan[0].arn
}
