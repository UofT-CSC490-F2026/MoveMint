output "topic_arn" {
  description = "SNS topic receiving the alerts."
  value       = aws_sns_topic.alerts.arn
}
