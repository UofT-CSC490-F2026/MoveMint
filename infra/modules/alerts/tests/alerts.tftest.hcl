# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-2:123456789012:movemint-dev-pipeline-alerts" }
  }
  mock_resource "aws_cloudwatch_event_rule" {
    defaults = { arn = "arn:aws:events:us-east-2:123456789012:rule/movemint-dev-pipeline-execution-failed" }
  }
}

variables {
  name              = "movemint-dev-pipeline"
  state_machine_arn = "arn:aws:states:us-east-2:123456789012:stateMachine:movemint-dev-pipeline"
  log_group_name    = "/movemint/dev/workflow-worker"
  alert_emails      = ["team@example.com"]
}

run "unsuccessful_executions_email_the_team" {
  command = apply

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
