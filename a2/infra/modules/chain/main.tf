# The chain state machine: silver runs in parallel, then gold, then training, each started
# with a request a prepare task writes once the stage before it is accepted.
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  name       = "movemint-${var.environment}-chain"
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region
  raw_arn    = "arn:aws:s3:::${var.raw_bucket}"
  clean_arn  = "arn:aws:s3:::${var.cleaned_bucket}"
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/movemint/${var.environment}/chain-worker"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "workflow" {
  name              = "/movemint/${var.environment}/chain"
  retention_in_days = var.log_retention_days
}

# Small task: it reads success records and writes request manifests, nothing else.
resource "aws_ecs_task_definition" "prepare" {
  family                   = "${local.name}-prepare"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.prepare.arn
  # Keep old revisions active: running executions still launch the revision they started with.
  skip_destroy = true

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "scratch"
  }

  container_definitions = jsonencode([{
    name                   = "worker"
    image                  = var.image
    essential              = true
    entryPoint             = ["python", "-m", "a2.infra.worker.chain_worker"]
    user                   = "10001"
    readonlyRootFilesystem = true
    environment = [
      { name = "AWS_REGION", value = local.region },
      { name = "AWS_DEFAULT_REGION", value = local.region },
      { name = "RAW_BUCKET", value = var.raw_bucket },
      { name = "CLEANED_BUCKET", value = var.cleaned_bucket },
    ]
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
        awslogs-stream-prefix = "prepare"
      }
    }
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

  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.prepare]
}

resource "aws_sfn_state_machine" "chain" {
  name     = local.name
  role_arn = aws_iam_role.orchestrator.arn
  type     = "STANDARD"
  definition = templatefile("${path.module}/chain.asl.json.tftpl", {
    cluster         = var.cluster_arn
    subnet_ids      = jsonencode(var.subnet_ids)
    security_group  = var.security_group_id
    prepare_task    = aws_ecs_task_definition.prepare.arn
    raw_bucket      = var.raw_bucket
    workflows       = var.workflows
    prepare_timeout = var.prepare_timeout_seconds
    execution       = var.execution_timeout_seconds
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.workflow.arn}:*"
    include_execution_data = false
    level                  = "ALL"
  }

  depends_on = [aws_iam_role_policy.orchestrator]
}

module "alerts" {
  source            = "../alerts"
  name              = local.name
  state_machine_arn = aws_sfn_state_machine.chain.arn
  log_group_name    = aws_cloudwatch_log_group.worker.name
  alert_emails      = var.alert_emails
}
