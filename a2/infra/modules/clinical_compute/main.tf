terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "environment" { type = string }
variable "raw_bucket_arn" { type = string }
variable "cleaned_bucket_arn" { type = string }
variable "container_image" {
  description = "Immutable ECR repository@sha256 digest. Null provisions infrastructure before the first release."
  type        = string
  default     = null
  validation {
    condition     = var.container_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.container_image))
    error_message = "Pin the image by ECR SHA-256 digest, never a mutable tag."
  }
}
variable "image_repository" {
  description = "The foundation's pipeline image repository; pinned images must come from it."
  type = object({
    arn = string
    url = string
  })
}
variable "memory_mib" { type = number }
variable "log_retention_days" { type = number }

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  name = "movemint-${var.environment}-clinical"
  trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ecs-tasks.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        # ECS does not currently support narrowing SourceArn to a specific cluster.
        ArnLike = { "aws:SourceArn" = "arn:${data.aws_partition.current.partition}:ecs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:*" }
      }
    }]
  })
}

resource "aws_ecs_cluster" "pipeline" {
  name = "movemint-${var.environment}"
}
resource "aws_cloudwatch_log_group" "clinical" {
  name              = "/movemint/${var.environment}/clinical"
  retention_in_days = var.log_retention_days
}
resource "aws_iam_role" "execution" {
  name               = "${local.name}-execution"
  assume_role_policy = local.trust
}
resource "aws_iam_role" "task" {
  name               = "${local.name}-task"
  assume_role_policy = local.trust
}

# Runtime permissions are for Arrow's C++ S3 client, not a boto3 application.
resource "aws_iam_role_policy" "execution" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
      { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"], Resource = var.image_repository.arn },
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.clinical.arn}:*" }
    ]
  })
}

resource "aws_iam_role_policy" "task" {
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetBucketLocation"], Resource = [var.raw_bucket_arn, var.cleaned_bucket_arn] },
      { Effect = "Allow", Action = ["s3:ListBucket"], Resource = var.raw_bucket_arn, Condition = { StringLike = { "s3:prefix" = ["uploads", "uploads/*"] } } },
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${var.raw_bucket_arn}/uploads/*" },
      # Arrow create_dir checks HeadBucket before writing. HeadBucket uses
      # ListBucket without s3:prefix, so the output bucket needs this metadata
      # permission. Object reads/writes remain restricted to runs/ below.
      { Effect = "Allow", Action = ["s3:ListBucket"], Resource = var.cleaned_bucket_arn },
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"], Resource = "${var.cleaned_bucket_arn}/runs/*" }
    ]
  })
}

resource "aws_ecs_task_definition" "clinical" {
  count                    = var.container_image == null ? 0 : 1
  family                   = local.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "1024"
  memory                   = tostring(var.memory_mib)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([{
    name        = "clinical", image = var.container_image, essential = true
    user        = "10001", readonlyRootFilesystem = true
    environment = [{ name = "AWS_REGION", value = data.aws_region.current.region }, { name = "AWS_DEFAULT_REGION", value = data.aws_region.current.region }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group = aws_cloudwatch_log_group.clinical.name, awslogs-region = data.aws_region.current.region, awslogs-stream-prefix = "task"
      }
    }
    # Match ECS's normalized empty fields so an unchanged plan does not create
    # a fresh task revision on every apply.
    mountPoints     = [], portMappings = [], systemControls = [], volumesFrom = []
    linuxParameters = { capabilities = { add = [], drop = ["ALL"] } }
  }])
  lifecycle {
    precondition {
      condition     = startswith(var.container_image, "${var.image_repository.url}@sha256:")
      error_message = "Use the foundation's immutable ECR image digest."
    }
  }
  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.task]
}

output "cluster_arn" { value = aws_ecs_cluster.pipeline.arn }
output "task_definition_arn" { value = try(aws_ecs_task_definition.clinical[0].arn, null) }
output "log_group" { value = aws_cloudwatch_log_group.clinical.name }
output "image" { value = var.container_image }
output "task_role_arn" { value = aws_iam_role.task.arn }
