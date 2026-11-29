output "state_machine_arn" {
  description = "Chain state machine to start with a chain request."
  value       = aws_sfn_state_machine.chain.arn
}

output "log_group" {
  description = "Log group of the prepare tasks."
  value       = aws_cloudwatch_log_group.worker.name
}

output "definition" {
  description = "Rendered state machine definition."
  value       = aws_sfn_state_machine.chain.definition
}

output "alerts_topic_arn" {
  description = "SNS topic receiving failed, timed-out and aborted chain alerts."
  value       = module.alerts.topic_arn
}
