locals {
  # Each stage may create only its own objects, so verification cannot rewrite
  # the tables it checks and processing cannot write its own verification.
  # run_prefix ("gold-" for the gold workflow) keeps each workflow to its own runs.
  runs    = "${local.clean_arn}/runs/${var.run_prefix}*"
  attempt = "${local.runs}/attempts/*"
  dataset_outputs = {
    single_leg_balance          = ["${local.attempt}/kinecal_single_leg_balance/*"]
    tandem_stance               = ["${local.attempt}/kinecal_tandem_stance/*"]
    semi_tandem_stance          = ["${local.attempt}/kinecal_semi_tandem_stance/*"]
    standing_straight_leg_raise = ["${local.attempt}/ui_prmd_standing_straight_leg_raise/*"]
    shoulder_abduction          = ["${local.attempt}/ui_prmd_shoulder_abduction/*"]
    exercise_gold               = ["${local.attempt}/exercise_gold/*"]
    clinical                    = ["${local.attempt}/ui_prmd/*"]
    rehab24                     = ["${local.attempt}/rehab24/*"]
    youtube                     = ["${local.attempt}/youtube/*", "${local.attempt}/inference_pose_frames.parquet"]
    kinecal                     = ["${local.attempt}/kinecal/*"]
    kinecal_fallers             = ["${local.attempt}/kinecal_fallers/*"]
    gold                        = ["${local.attempt}/gold/*"]
    frontend                    = ["${local.attempt}/frontend/*"]
    training                    = ["${local.attempt}/training/*"]
  }
  write_paths = {
    process = concat(flatten([for dataset in var.datasets : local.dataset_outputs[dataset]]), ["${local.attempt}/processed.json"])
    verify  = ["${local.attempt}/verified.json"]
    record  = ["${local.runs}/SUCCESS.json"]
  }
  # Silver stages read and write tables through Arrow's S3 filesystem;
  # gold, frontend and training use plain boto3 GetObject/PutObject on staged local copies.
  uses_arrow = length(setintersection(var.datasets, ["clinical", "youtube", "rehab24", "kinecal", "kinecal_fallers", "single_leg_balance", "tandem_stance", "semi_tandem_stance", "standing_straight_leg_raise", "shoulder_abduction"])) > 0
  # Silver process and verify may also read reviewed batches under raw/datasets/ (prepare --s3-prefix).
  read_paths = {
    for stage in local.stages : stage => concat(
      ["${local.raw_arn}/uploads/*", "${local.clean_arn}/runs/*"],
      local.uses_arrow && stage != "record" ? ["${local.raw_arn}/datasets/*"] : [],
    )
  }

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

# One role per stage; see IAM.md for why each permission is needed.
resource "aws_iam_role" "worker" {
  for_each           = local.stages
  name               = "${local.name}-${each.key}"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role_policy" "worker" {
  for_each = local.stages
  role     = aws_iam_role.worker[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Effect   = "Allow"
          Action   = ["s3:GetObject", "s3:GetObjectVersion"]
          Resource = local.read_paths[each.key]
        },
        {
          Effect   = "Allow"
          Action   = ["s3:PutObject"]
          Resource = local.write_paths[each.key]
        },
      ],
      # Arrow's S3 filesystem checks bucket location and lists before reading or
      # writing tables. A filter, not a conditional: the statements differ in shape.
      [for statement in [
        {
          Effect   = "Allow"
          Action   = ["s3:GetBucketLocation"]
          Resource = [local.raw_arn, local.clean_arn]
        },
        {
          Effect    = "Allow"
          Action    = ["s3:ListBucket"]
          Resource  = local.raw_arn
          Condition = { StringLike = { "s3:prefix" = ["uploads", "uploads/*"] } }
        },
        {
          Effect   = "Allow"
          Action   = ["s3:ListBucket"]
          Resource = local.clean_arn
        },
      ] : statement if each.key != "record" && local.uses_arrow],
      # Only Arrow's table writes in processing use multipart uploads.
      each.key == "process" && local.uses_arrow ? [
        {
          Effect   = "Allow"
          Action   = ["s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
          Resource = local.write_paths.process
        },
      ] : [],
    )
  })
}

# Step Functions runs, watches, and stops the stage tasks.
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
        Resource  = [for task in aws_ecs_task_definition.worker : task.arn]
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
        Resource  = concat([aws_iam_role.execution.arn], [for role in aws_iam_role.worker : role.arn])
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      },
      {
        # The ECS .sync integration manages this fixed EventBridge rule.
        Effect   = "Allow"
        Action   = ["events:PutTargets", "events:PutRule", "events:DescribeRule"]
        Resource = "arn:aws:events:${local.region}:${local.account_id}:rule/StepFunctionsGetEventsForECSTaskRule"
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
