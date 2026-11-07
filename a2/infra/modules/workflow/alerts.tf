# Emails the team when an execution ends in any state other than success, so
# failures are noticed without polling. Each address must confirm AWS's
# subscription email before it receives alerts.
#
# The topic uses no customer-managed key: EventBridge cannot publish to topics
# encrypted with the AWS-managed SNS key, and messages hold only execution
# names and statuses, never pipeline data.
resource "aws_sns_topic" "alerts" {
  name = "${local.name}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  for_each  = toset(var.alert_emails)
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.value
}

resource "aws_cloudwatch_event_rule" "execution_failed" {
  name        = "${local.name}-execution-failed"
  description = "MoveMint ${var.environment} workflow executions that did not succeed"
  event_pattern = jsonencode({
    source      = ["aws.states"]
    detail-type = ["Step Functions Execution Status Change"]
    detail = {
      stateMachineArn = [aws_sfn_state_machine.pipeline.arn]
      status          = ["FAILED", "TIMED_OUT", "ABORTED"]
    }
  })
}

resource "aws_cloudwatch_event_target" "alerts" {
  rule = aws_cloudwatch_event_rule.execution_failed.name
  arn  = aws_sns_topic.alerts.arn

  input_transformer {
    input_paths = {
      name      = "$.detail.name"
      status    = "$.detail.status"
      execution = "$.detail.executionArn"
    }
    input_template = "\"MoveMint ${var.environment} workflow execution <name> ended <status>. Inspect the ${aws_cloudwatch_log_group.worker.name} logs. Execution: <execution>\""
  }
}

# Only this rule may publish to the topic.
resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.alerts.arn
      Condition = {
        ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.execution_failed.arn }
      }
    }]
  })
}
