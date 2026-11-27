output "plan_id" {
  description = "AWS Backup plan that snapshots the environment's buckets."
  value       = aws_backup_plan.data.id
}

output "role_arn" {
  description = "Role AWS Backup uses for these buckets' backup and restore jobs."
  value       = aws_iam_role.backup.arn
}
