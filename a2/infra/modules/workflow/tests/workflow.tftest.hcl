# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
  # The provider validates ARN arguments, so mocked ARNs must be well formed.
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = { arn = "arn:aws:ecs:us-east-2:123456789012:task-definition/mock:1" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:mock" }
  }
  mock_resource "aws_sfn_state_machine" {
    defaults = { arn = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-pipeline" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-2:123456789012:movemint-dev-pipeline-alerts" }
  }
  mock_resource "aws_cloudwatch_event_rule" {
    defaults = { arn = "arn:aws:events:us-east-2:123456789012:rule/movemint-dev-pipeline-execution-failed" }
  }
}

variables {
  environment = "dev"
  image_repository = {
    arn = "arn:aws:ecr:us-east-2:123456789012:repository/movemint-pipelines"
    url = "123456789012.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines"
  }
  image              = "123456789012.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  cluster_arn        = "arn:aws:ecs:us-east-2:123456789012:cluster/movemint-dev"
  subnet_ids         = ["subnet-a", "subnet-b"]
  security_group_id  = "sg-task"
  raw_bucket         = "movemint-dev-raw-x"
  cleaned_bucket     = "movemint-dev-cleaned-x"
  log_retention_days = 14
}

run "each_stage_writes_only_its_own_objects" {
  command = apply

  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["process"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/ui_prmd/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/youtube/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/inference_pose_frames.parquet",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/kinecal/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/kinecal_fallers/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/processed.json",
    ]
    error_message = "Process may write only its tables, inference reference and receipt."
  }
  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["verify"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/attempts/*/verified.json",
    ]
    error_message = "Verify may write only its verification report."
  }
  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["record"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/*/SUCCESS.json",
    ]
    error_message = "Record may write only success records."
  }
}

run "stage_permissions_are_minimal" {
  command = apply

  assert {
    condition = alltrue([for policy in aws_iam_role_policy.worker :
      jsondecode(policy.policy).Statement[0].Action == ["s3:GetObject", "s3:GetObjectVersion"]
    ])
    error_message = "Every stage reads objects with GetObject and GetObjectVersion only."
  }
  assert {
    condition = {
      for stage, policy in aws_iam_role_policy.worker : stage => length([
        for statement in jsondecode(policy.policy).Statement : statement if contains(statement.Action, "s3:AbortMultipartUpload")
      ])
    } == { process = 1, verify = 0, record = 0 }
    error_message = "Only processing uses multipart uploads."
  }
  assert {
    condition = length([
      for statement in jsondecode(aws_iam_role_policy.worker["record"].policy).Statement : statement if contains(statement.Action, "s3:ListBucket")
    ]) == 0
    error_message = "Record needs no bucket listing."
  }
  assert {
    condition = alltrue(flatten([for policy in aws_iam_role_policy.worker :
      [for statement in jsondecode(policy.policy).Statement : !anytrue([for action in statement.Action : startswith(action, "s3:Delete")])]
    ]))
    error_message = "Worker roles must never delete objects."
  }
}

run "containers_run_hardened_with_their_stage_command" {
  command = apply

  assert {
    condition = alltrue([for stage, task in aws_ecs_task_definition.worker :
      jsondecode(task.container_definitions)[0].command == [stage]
    ])
    error_message = "Each task definition must run its own stage."
  }
  assert {
    condition = alltrue([for task in aws_ecs_task_definition.worker :
      jsondecode(task.container_definitions)[0].readonlyRootFilesystem && jsondecode(task.container_definitions)[0].user == "10001"
    ])
    error_message = "Workers must run as non-root with a read-only root filesystem."
  }
  assert {
    condition = alltrue([for task in aws_ecs_task_definition.worker :
      jsondecode(task.container_definitions)[0].linuxParameters.capabilities.drop == ["ALL"]
    ])
    error_message = "Workers must drop all Linux capabilities."
  }
}

run "state_machine_is_logged_without_execution_data" {
  command = apply

  assert {
    condition     = aws_sfn_state_machine.pipeline.type == "STANDARD"
    error_message = "The workflow must be a Standard state machine."
  }
  assert {
    condition     = aws_sfn_state_machine.pipeline.logging_configuration[0].level == "ALL" && !aws_sfn_state_machine.pipeline.logging_configuration[0].include_execution_data
    error_message = "Log every event without copying execution data into logs."
  }
  assert {
    condition     = jsondecode(aws_sfn_state_machine.pipeline.definition).States.CheckProcess.Choices[1].Next == "Rejected"
    error_message = "Invalid input must fail without a retry."
  }
}

run "rejects_mutable_image_tags" {
  command = plan
  variables {
    image = "123456789012.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines:latest"
  }
  expect_failures = [aws_ecs_task_definition.worker]
}

run "unsuccessful_executions_email_the_team" {
  command = apply
  variables {
    alert_emails = ["team@example.com"]
  }

  assert {
    condition = jsondecode(aws_cloudwatch_event_rule.execution_failed.event_pattern).detail == {
      stateMachineArn = ["arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-pipeline"]
      status          = ["FAILED", "TIMED_OUT", "ABORTED"]
    }
    error_message = "Alert on every unsuccessful outcome of this state machine only."
  }
  assert {
    condition     = aws_cloudwatch_event_target.alerts.arn == aws_sns_topic.alerts.arn
    error_message = "Matching events must be sent to the alert topic."
  }
  assert {
    condition     = jsondecode(aws_sns_topic_policy.alerts.policy).Statement[0].Condition.ArnEquals["aws:SourceArn"] == aws_cloudwatch_event_rule.execution_failed.arn
    error_message = "Only the failure rule may publish to the alert topic."
  }
  assert {
    condition     = keys(aws_sns_topic_subscription.email) == ["team@example.com"] && aws_sns_topic_subscription.email["team@example.com"].protocol == "email"
    error_message = "Each alert address gets an email subscription."
  }
}

run "default_sizing_matches_tested_deployment" {
  command = apply

  assert {
    condition     = alltrue([for task in aws_ecs_task_definition.worker : task.cpu == "1024" && task.memory == "4096" && length(task.ephemeral_storage) == 0])
    error_message = "Defaults must keep the tested 1 vCPU, 4 GiB, default-storage tasks."
  }
  assert {
    condition = [for stage in ["Process", "Verify", "Record"] : jsondecode(aws_sfn_state_machine.pipeline.definition).States[stage].TimeoutSeconds] == [1200, 1200, 600] && (
    jsondecode(aws_sfn_state_machine.pipeline.definition).TimeoutSeconds == 7200)
    error_message = "Defaults must keep the tested stage and execution timeouts."
  }
}

run "sizing_and_timeouts_are_configurable" {
  command = apply
  variables {
    task_cpu                  = 2048
    task_memory_mib           = 8192
    ephemeral_storage_gib     = 50
    stage_timeout_seconds     = { process = 3600, verify = 1800, record = 600 }
    execution_timeout_seconds = 12000
  }

  assert {
    condition     = alltrue([for task in aws_ecs_task_definition.worker : task.cpu == "2048" && task.memory == "8192" && task.ephemeral_storage[0].size_in_gib == 50])
    error_message = "Task size and scratch storage must follow the variables."
  }
  assert {
    condition     = jsondecode(aws_sfn_state_machine.pipeline.definition).States.Process.TimeoutSeconds == 3600
    error_message = "Stage timeouts must follow the variables."
  }
}

run "rejects_memory_fargate_cannot_pair_with_cpu" {
  command = plan
  variables {
    task_cpu        = 1024
    task_memory_mib = 16384
  }
  expect_failures = [var.task_memory_mib]
}

run "rejects_execution_timeout_shorter_than_two_attempts" {
  command = plan
  variables {
    execution_timeout_seconds = 3000
  }
  expect_failures = [aws_sfn_state_machine.pipeline]
}

run "gold_instance_writes_only_gold_runs" {
  command = apply
  variables {
    name       = "gold"
    log_name   = "gold"
    datasets   = ["gold"]
    run_prefix = "gold-"
  }

  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["process"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/gold-*/attempts/*/gold/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/gold-*/attempts/*/processed.json",
    ]
    error_message = "Gold processing may write only gold tables and its receipt in gold runs."
  }
  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["record"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/gold-*/SUCCESS.json",
    ]
    error_message = "Gold record may write only gold success records."
  }
  assert {
    condition     = alltrue([for policy in aws_iam_role_policy.worker : length(jsondecode(policy.policy).Statement) == 2])
    error_message = "Gold stages use boto3 only: no listing, bucket-location or multipart grants."
  }
  assert {
    condition = contains(jsondecode(aws_sfn_state_machine.pipeline.definition).States.ValidateRequest.Choices[0].And, {
      Variable = "$.dataset", StringEquals = "gold"
    })
    error_message = "The gold state machine accepts only gold requests."
  }
  assert {
    condition     = aws_sfn_state_machine.pipeline.name == "movemint-dev-gold" && aws_cloudwatch_log_group.worker.name == "/movemint/dev/gold-worker"
    error_message = "Gold resources must not collide with the silver workflow's names."
  }
}

run "training_instance_writes_only_training_runs" {
  command = apply
  variables {
    name       = "training"
    log_name   = "training"
    datasets   = ["training"]
    run_prefix = "train-"
  }

  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.worker["process"].policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/train-*/attempts/*/training/*",
      "arn:aws:s3:::movemint-dev-cleaned-x/runs/train-*/attempts/*/processed.json",
    ]
    error_message = "Training may write only its artifacts and receipt in train-* runs."
  }
  assert {
    condition     = alltrue([for policy in aws_iam_role_policy.worker : length(jsondecode(policy.policy).Statement) == 2])
    error_message = "Training stages use boto3 only: no listing, bucket-location or multipart grants."
  }
  assert {
    condition     = aws_sfn_state_machine.pipeline.name == "movemint-dev-training"
    error_message = "Each pipeline gets its own state machine."
  }
}
