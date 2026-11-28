# Emails the team when a state machine execution ends in any state other than success.
# Each address must confirm AWS's subscription email before it receives alerts. The topic
# uses no customer-managed key: EventBridge cannot publish to topics encrypted with the
# AWS-managed SNS key, and messages hold only execution names and statuses.
resource "aws_sns_topic" "alerts" {
  name = "${var.name}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  for_each  = toset(var.alert_emails)
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.value
}

resource "aws_cloudwatch_event_rule" "execution_failed" {
  name        = "${var.name}-execution-failed"
  description = "${var.name} executions that did not succeed"
  event_pattern = jsonencode({
    source      = ["aws.states"]
    detail-type = ["Step Functions Execution Status Change"]
    detail = {
      stateMachineArn = [var.state_machine_arn]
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
    input_template = "\"${var.name} execution <name> ended <status>. Inspect the ${var.log_group_name} logs. Execution: <execution>\""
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
