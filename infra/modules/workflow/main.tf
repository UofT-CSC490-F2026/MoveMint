# One data workflow (a dataset pipeline or the frontend-session batch; infra/WORKFLOW.md): a Step Functions
# state machine that runs three Fargate stages in order on the pinned worker image:
#   process -> writes a candidate run (an attempt) to the cleaned bucket
#   verify  -> a separate task recomputes from the same pinned inputs; the tables must match
#   record  -> conditionally creates runs/<run_id>/SUCCESS.json, the only thing downstream code trusts
# The definition's first Choice step (dataset_rule below) refuses any dataset not in var.datasets.
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  name       = "movemint-${var.environment}-${var.name}"
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region
  raw_arn    = "arn:aws:s3:::${var.raw_bucket}"
  clean_arn  = "arn:aws:s3:::${var.cleaned_bucket}"
  stages     = toset(["process", "verify", "record"])

  # A single accepted dataset renders a plain condition instead of a one-item Or.
  dataset_choices = [for dataset in var.datasets : { Variable = "$.dataset", StringEquals = dataset }]
  dataset_rule    = length(var.datasets) == 1 ? jsonencode(local.dataset_choices[0]) : jsonencode({ Or = local.dataset_choices })
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/movemint/${var.environment}/${var.log_name}-worker"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "workflow" {
  name              = "/movemint/${var.environment}/${var.log_name}"
  retention_in_days = var.log_retention_days
}

# One task definition per stage, all running the same pinned worker image.
resource "aws_ecs_task_definition" "worker" {
  for_each                 = local.stages
  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = tostring(var.task_cpu)
  memory                   = tostring(var.task_memory_mib)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.worker[each.key].arn
  # Keep old revisions active: running executions still launch the revision they started with.
  skip_destroy = true

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "scratch"
  }

  dynamic "ephemeral_storage" {
    for_each = var.ephemeral_storage_gib == null ? [] : [var.ephemeral_storage_gib]
    content {
      size_in_gib = ephemeral_storage.value
    }
  }

  container_definitions = jsonencode([{
    name                   = "worker"
    image                  = var.image
    essential              = true
    command                = [each.key]
    user                   = "10001"
    readonlyRootFilesystem = true
    environment = [
      { name = "AWS_REGION", value = local.region },
      { name = "AWS_DEFAULT_REGION", value = local.region },
      { name = "RAW_BUCKET", value = var.raw_bucket },
      { name = "CLEANED_BUCKET", value = var.cleaned_bucket },
      { name = "WORKFLOW_IMAGE", value = var.image },
    ]
    # The read-only root filesystem leaves only this scratch volume writable.
    mountPoints = [{
      sourceVolume  = "scratch"
      containerPath = "/tmp"
      readOnly      = false
    }]
    linuxParameters = {
      capabilities = {
        add  = []
        drop = ["ALL"]
      }
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.worker.name
        awslogs-region        = local.region
        awslogs-stream-prefix = each.key
      }
    }
    # Match ECS's normalized empty fields so an unchanged plan does not create
    # a fresh task revision on every apply.
    portMappings   = []
    systemControls = []
    volumesFrom    = []
  }])

  lifecycle {
    precondition {
      condition     = startswith(var.image, "${var.image_repository.url}@sha256:")
      error_message = "Use the environment foundation's immutable ECR image digest."
    }
  }

  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.worker]
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = local.name
  role_arn = aws_iam_role.orchestrator.arn
  type     = "STANDARD"
  definition = templatefile("${path.module}/workflow.asl.json.tftpl", {
    cluster        = var.cluster_arn
    subnet_ids     = jsonencode(var.subnet_ids)
    security_group = var.security_group_id
    process_task   = aws_ecs_task_definition.worker["process"].arn
    verify_task    = aws_ecs_task_definition.worker["verify"].arn
    record_task    = aws_ecs_task_definition.worker["record"].arn
    cleaned_bucket = var.cleaned_bucket
    timeouts       = var.stage_timeout_seconds
    execution      = var.execution_timeout_seconds
    dataset_rule   = local.dataset_rule
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.workflow.arn}:*"
    include_execution_data = false
    level                  = "ALL"
  }

  lifecycle {
    precondition {
      # The workflow makes up to two whole attempts of every stage.
      condition     = var.execution_timeout_seconds >= 2 * sum(values(var.stage_timeout_seconds))
      error_message = "execution_timeout_seconds must cover two attempts of every stage."
    }
  }

  depends_on = [aws_iam_role_policy.orchestrator]
}
