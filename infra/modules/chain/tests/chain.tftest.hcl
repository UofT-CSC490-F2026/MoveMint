# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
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
    defaults = { arn = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-chain" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-2:123456789012:movemint-dev-chain-alerts" }
  }
  mock_resource "aws_cloudwatch_event_rule" {
    defaults = { arn = "arn:aws:events:us-east-2:123456789012:rule/movemint-dev-chain-execution-failed" }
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
  workflows = {
    silver   = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-pipeline"
    gold     = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-gold"
    training = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-training"
  }
}

run "prepare_task_creates_only_requests" {
  command = apply

  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.prepare.policy).Statement : statement.Resource if statement.Action == ["s3:PutObject"]][0] == [
      "arn:aws:s3:::movemint-dev-raw-x/uploads/gold-*/request.json",
      "arn:aws:s3:::movemint-dev-raw-x/uploads/gold-*/sources/*",
      "arn:aws:s3:::movemint-dev-raw-x/uploads/train-*/request.json",
      "arn:aws:s3:::movemint-dev-raw-x/uploads/train-*/sources/*",
      "arn:aws:s3:::movemint-dev-raw-x/uploads/chain-*/requests/*",
    ]
    error_message = "The prepare task may create only gold and training requests and chain references."
  }
  assert {
    condition     = !strcontains(aws_iam_role_policy.prepare.policy, "movemint-dev-cleaned-x/runs/*/attempts")
    error_message = "The prepare task must not read or write attempt outputs."
  }
}

run "orchestrator_starts_only_the_three_workflows" {
  command = apply

  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.orchestrator.policy).Statement : statement.Resource if statement.Action == ["states:StartExecution"]][0] == [
      "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-pipeline",
      "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-gold",
      "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-training",
    ]
    error_message = "The chain may start only the silver, gold and training workflows."
  }
  assert {
    condition = [for statement in jsondecode(aws_iam_role_policy.orchestrator.policy).Statement : statement.Resource if statement.Action == ["states:DescribeExecution", "states:StopExecution"]][0] == [
      "arn:aws:states:us-east-2:123456789012:execution:movemint-dev-pipeline:*",
      "arn:aws:states:us-east-2:123456789012:execution:movemint-dev-gold:*",
      "arn:aws:states:us-east-2:123456789012:execution:movemint-dev-training:*",
    ]
    error_message = "The chain may watch and stop only executions of its three workflows."
  }
}

run "definition_runs_silver_then_gold_then_training" {
  command = apply

  assert {
    condition = (
      jsondecode(aws_sfn_state_machine.chain.definition).StartAt == "Silver" &&
      jsondecode(aws_sfn_state_machine.chain.definition).States.Silver.Next == "PrepareGold" &&
      jsondecode(aws_sfn_state_machine.chain.definition).States.StartGold.Next == "PrepareTraining" &&
      jsondecode(aws_sfn_state_machine.chain.definition).States.StartTraining.Next == "Finish"
    )
    error_message = "The chain must run silver, then gold, then training."
  }
  assert {
    condition = (
      jsondecode(aws_sfn_state_machine.chain.definition).States.StartGold.Parameters.StateMachineArn == var.workflows.gold &&
      jsondecode(aws_sfn_state_machine.chain.definition).States.StartTraining.Parameters.StateMachineArn == var.workflows.training
    )
    error_message = "Each stage must start its own workflow."
  }
}

run "image_must_be_a_pinned_foundation_digest" {
  command = plan

  variables {
    image = "123456789012.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines:latest"
  }

  expect_failures = [aws_ecs_task_definition.prepare]
}
