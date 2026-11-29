locals {
  task_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${local.region}:${local.account_id}:*" }
      }
    }]
  })
  # Requests the prepare task creates: gold and training manifests, their pinned source
  # files (gold's YouTube manifest, training's manifest), and the chain's own request references.
  request_writes = [
    "${local.raw_arn}/uploads/gold-*/request.json",
    "${local.raw_arn}/uploads/gold-*/sources/*",
    "${local.raw_arn}/uploads/train-*/request.json",
    "${local.raw_arn}/uploads/train-*/sources/*",
    "${local.raw_arn}/uploads/chain-*/requests/*",
  ]
  workflow_arns = [var.workflows.silver, var.workflows.gold, var.workflows.training]
}

# Pulls the image and writes logs before the container starts.
resource "aws_iam_role" "execution" {
  name               = "${local.name}-execution"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role_policy" "execution" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
        Resource = var.image_repository.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.worker.arn}:*"
      },
    ]
  })
}

# Reads chain requests and success records; creates the next requests only.
resource "aws_iam_role" "prepare" {
  name               = "${local.name}-prepare"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role_policy" "prepare" {
  role = aws_iam_role.prepare.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Reading back what it writes lets a retried task reuse an identical request.
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion"]
        Resource = concat(["${local.raw_arn}/uploads/chain-*/*", "${local.clean_arn}/runs/*/SUCCESS.json"], local.request_writes)
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = local.request_writes
      },
      {
        # Without it a missing SUCCESS.json reads as AccessDenied, not NoSuchKey; lists keys only.
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = local.clean_arn
      },
    ]
  })
}

# Step Functions runs the prepare tasks, starts and watches the child workflows, and reads
# the request references the prepare tasks write.
resource "aws_iam_role" "orchestrator" {
  name = "${local.name}-orchestrator"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "states.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account_id }
        ArnEquals    = { "aws:SourceArn" = "arn:aws:states:${local.region}:${local.account_id}:stateMachine:${local.name}" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "orchestrator" {
  role = aws_iam_role.orchestrator.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = ["ecs:RunTask"]
        Resource  = [aws_ecs_task_definition.prepare.arn]
        Condition = { ArnEquals = { "ecs:cluster" = var.cluster_arn } }
      },
      {
        Effect   = "Allow"
        Action   = ["ecs:StopTask", "ecs:DescribeTasks"]
        Resource = "arn:aws:ecs:${local.region}:${local.account_id}:task/${split("/", var.cluster_arn)[1]}/*"
      },
      {
        Effect    = "Allow"
        Action    = ["iam:PassRole"]
        Resource  = [aws_iam_role.execution.arn, aws_iam_role.prepare.arn]
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      },
      {
        Effect   = "Allow"
        Action   = ["states:StartExecution"]
        Resource = local.workflow_arns
      },
      {
        Effect   = "Allow"
        Action   = ["states:DescribeExecution", "states:StopExecution"]
        Resource = [for arn in local.workflow_arns : "${replace(arn, ":stateMachine:", ":execution:")}:*"]
      },
      {
        # The ECS and Step Functions .sync integrations manage these fixed EventBridge rules.
        Effect = "Allow"
        Action = ["events:PutTargets", "events:PutRule", "events:DescribeRule"]
        Resource = [
          "arn:aws:events:${local.region}:${local.account_id}:rule/StepFunctionsGetEventsForECSTaskRule",
          "arn:aws:events:${local.region}:${local.account_id}:rule/StepFunctionsGetEventsForStepFunctionsExecutionRule",
        ]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.raw_arn}/uploads/chain-*/requests/*"
      },
      {
        # CloudWatch's log-delivery management APIs require Resource '*'.
        Effect = "Allow"
        Action = [
          "logs:CreateLogDelivery",
          "logs:GetLogDelivery",
          "logs:UpdateLogDelivery",
          "logs:DeleteLogDelivery",
          "logs:ListLogDeliveries",
          "logs:PutResourcePolicy",
          "logs:DescribeResourcePolicies",
          "logs:DescribeLogGroups",
        ]
        Resource = "*"
      },
    ]
  })
}
