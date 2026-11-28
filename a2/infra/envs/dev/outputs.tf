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
