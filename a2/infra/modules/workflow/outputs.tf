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
