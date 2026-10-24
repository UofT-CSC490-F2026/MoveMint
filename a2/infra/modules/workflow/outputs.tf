output "state_machine_arn" {
  description = "State machine to start with a run request."
  value       = aws_sfn_state_machine.pipeline.arn
}

output "log_group" {
  description = "Log group containing every stage's worker output."
  value       = aws_cloudwatch_log_group.worker.name
}

output "definition" {
  description = "Rendered state machine definition."
  value       = aws_sfn_state_machine.pipeline.definition
}

output "alerts_topic_arn" {
  description = "SNS topic receiving failed, timed-out, and aborted execution alerts."
  value       = aws_sns_topic.alerts.arn
}
