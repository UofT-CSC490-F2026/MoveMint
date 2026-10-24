terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "environment" { type = string }
variable "image" { type = string }
variable "cluster_arn" { type = string }
variable "subnet_ids" { type = list(string) }
variable "security_group_id" { type = string }
variable "raw_bucket" { type = string }
variable "cleaned_bucket" { type = string }
variable "log_retention_days" { type = number }

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_ecr_repository" "pipeline" { name = "movemint-pipelines" }

locals {
  name      = "movemint-${var.environment}-pipeline"
  raw_arn   = "arn:aws:s3:::${var.raw_bucket}"
  clean_arn = "arn:aws:s3:::${var.cleaned_bucket}"
  phases    = toset(["process", "verify", "record"])
  # Each stage may create only its own objects, so verification cannot rewrite
  # the tables it checks and processing cannot write its own verification.
  attempt = "${local.clean_arn}/runs/*/attempts/*"
  write_paths = {
    process = ["${local.attempt}/ui_prmd/*", "${local.attempt}/youtube/*", "${local.attempt}/inference_pose_frames.parquet", "${local.attempt}/processed.json"]
    verify  = ["${local.attempt}/verified.json"]
    record  = ["${local.clean_arn}/runs/*/SUCCESS.json"]
  }
  # Generated from boto3 source with IAM Policy Autopilot. Environmental
  # narrowing removes unused ACL, object-lock, tagging, access-point and KMS
  # permissions: these buckets use enforced ownership and SSE-S3.
  generated_actions = toset(flatten([for p in jsondecode(file("${path.module}/iam-worker-baseline.json")).Policies :
    [for statement in p.Policy.Statement : statement.Action]
  ]))
  read_actions  = setintersection(local.generated_actions, toset(["s3:GetObject", "s3:GetObjectVersion"]))
  write_actions = setintersection(local.generated_actions, toset(["s3:PutObject"]))
  task_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ecs-tasks.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:*" }
      }
    }]
  })
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/movemint/${var.environment}/workflow-worker"
  retention_in_days = var.log_retention_days
}
resource "aws_cloudwatch_log_group" "workflow" {
  name              = "/movemint/${var.environment}/workflow"
  retention_in_days = var.log_retention_days
}
resource "aws_iam_role" "execution" {
  name               = "${local.name}-execution"
  assume_role_policy = local.task_trust
}
resource "aws_iam_role_policy" "execution" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"], Resource = data.aws_ecr_repository.pipeline.arn },
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.worker.arn}:*" }
    ]
  })
}
resource "aws_iam_role" "worker" {
  for_each           = local.phases
  name               = "${local.name}-${each.key}"
  assume_role_policy = local.task_trust
}
resource "aws_iam_role_policy" "worker" {
  for_each = local.phases
  role     = aws_iam_role.worker[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = local.read_actions, Resource = ["${local.raw_arn}/uploads/*", "${local.clean_arn}/runs/*"] },
      { Effect = "Allow", Action = local.write_actions, Resource = local.write_paths[each.key] }
      ], [for statement in [
        # Shared Arrow filesystem API needs metadata/listing support.
        { Effect = "Allow", Action = ["s3:GetBucketLocation"], Resource = [local.raw_arn, local.clean_arn] },
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = local.raw_arn, Condition = { StringLike = { "s3:prefix" = ["uploads", "uploads/*"] } } },
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = local.clean_arn }
      ] : statement if each.key != "record"], each.key == "process" ? [
      # Only Arrow's table writes in processing use multipart uploads.
      { Effect = "Allow", Action = ["s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"], Resource = local.write_paths.process }
    ] : [])
  })
}

resource "aws_ecs_task_definition" "worker" {
  for_each                 = local.phases
  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "1024"
  memory                   = "4096"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.worker[each.key].arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  volume { name = "scratch" }
  container_definitions = jsonencode([{
    name    = "worker", image = var.image, essential = true, user = "10001", readonlyRootFilesystem = true
    command = [each.key]
    environment = [
      { name = "AWS_REGION", value = data.aws_region.current.region },
      { name = "AWS_DEFAULT_REGION", value = data.aws_region.current.region },
      { name = "RAW_BUCKET", value = var.raw_bucket }, { name = "CLEANED_BUCKET", value = var.cleaned_bucket },
      { name = "WORKFLOW_IMAGE", value = var.image }
    ]
    mountPoints     = [{ sourceVolume = "scratch", containerPath = "/tmp", readOnly = false }]
    portMappings    = [], systemControls = [], volumesFrom = []
    linuxParameters = { capabilities = { add = [], drop = ["ALL"] } }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group = aws_cloudwatch_log_group.worker.name, awslogs-region = data.aws_region.current.region, awslogs-stream-prefix = each.key
      }
    }
  }])
  lifecycle {
    precondition {
      condition     = startswith(var.image, "${data.aws_ecr_repository.pipeline.repository_url}@sha256:")
      error_message = "Use the environment foundation's immutable ECR image digest."
    }
  }
  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.worker]
}

resource "aws_iam_role" "orchestrator" {
  name = "${local.name}-orchestrator"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "states.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnEquals    = { "aws:SourceArn" = "arn:aws:states:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:stateMachine:${local.name}" }
      }
    }]
  })
}
resource "aws_iam_role_policy" "orchestrator" {
  role = aws_iam_role.orchestrator.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecs:RunTask"], Resource = [for task in aws_ecs_task_definition.worker : task.arn], Condition = { ArnEquals = { "ecs:cluster" = var.cluster_arn } } },
      { Effect = "Allow", Action = ["ecs:StopTask", "ecs:DescribeTasks"], Resource = "arn:aws:ecs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:task/${split("/", var.cluster_arn)[1]}/*" },
      { Effect = "Allow", Action = ["iam:PassRole"], Resource = concat([aws_iam_role.execution.arn], [for role in aws_iam_role.worker : role.arn]), Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } } },
      { Effect = "Allow", Action = ["events:PutTargets", "events:PutRule", "events:DescribeRule"], Resource = "arn:aws:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:rule/StepFunctionsGetEventsForECSTaskRule" },
      # CloudWatch's log-delivery management APIs require Resource '*'.
      { Effect = "Allow", Action = ["logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery", "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups"], Resource = "*" }
    ]
  })
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = local.name
  role_arn = aws_iam_role.orchestrator.arn
  type     = "STANDARD"
  definition = templatefile("${path.module}/workflow.asl.json.tftpl", {
    cluster        = var.cluster_arn, subnet_ids = jsonencode(var.subnet_ids), security_group = var.security_group_id
    process_task   = aws_ecs_task_definition.worker["process"].arn
    verify_task    = aws_ecs_task_definition.worker["verify"].arn
    record_task    = aws_ecs_task_definition.worker["record"].arn
    cleaned_bucket = var.cleaned_bucket
  })
  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.workflow.arn}:*"
    include_execution_data = false
    level                  = "ALL"
  }
  tags       = { Project = "MoveMint", Environment = var.environment, ManagedBy = "Terraform" }
  depends_on = [aws_iam_role_policy.orchestrator]
}

output "state_machine_arn" { value = aws_sfn_state_machine.pipeline.arn }
output "log_group" { value = aws_cloudwatch_log_group.worker.name }
output "definition" { value = aws_sfn_state_machine.pipeline.definition }
