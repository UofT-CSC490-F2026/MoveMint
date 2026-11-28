# Emails the team when an execution fails, times out or is aborted (see modules/alerts).
module "alerts" {
  source            = "../alerts"
  name              = local.name
  state_machine_arn = aws_sfn_state_machine.pipeline.arn
  log_group_name    = aws_cloudwatch_log_group.worker.name
  alert_emails      = var.alert_emails
}

# The alert resources used to live in this module; keep the deployed ones.
moved {
  from = aws_sns_topic.alerts
  to   = module.alerts.aws_sns_topic.alerts
}

moved {
  from = aws_sns_topic_subscription.email
  to   = module.alerts.aws_sns_topic_subscription.email
}

moved {
  from = aws_cloudwatch_event_rule.execution_failed
  to   = module.alerts.aws_cloudwatch_event_rule.execution_failed
}

moved {
  from = aws_cloudwatch_event_target.alerts
  to   = module.alerts.aws_cloudwatch_event_target.alerts
}

moved {
  from = aws_sns_topic_policy.alerts
  to   = module.alerts.aws_sns_topic_policy.alerts
}
