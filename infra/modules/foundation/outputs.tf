output "state_bucket" {
  description = "Bucket holding every environment's Terraform state."
  value       = aws_s3_bucket.persistent["state"].id
}

output "recovery_bucket" {
  description = "Bucket holding earlier hash-verified manual snapshots; AWS Backup now writes to backup_vault_name."
  value       = aws_s3_bucket.persistent["recovery"].id
}

output "repository_name" {
  description = "Name of the pipeline image repository; environments look it up by this name."
  value       = aws_ecr_repository.pipeline.name
}

output "repository_url" {
  description = "ECR repository for pinned pipeline images."
  value       = aws_ecr_repository.pipeline.repository_url
}

output "repository_arn" {
  description = "ARN of the pipeline image repository."
  value       = aws_ecr_repository.pipeline.arn
}

output "backup_vault_name" {
  description = "AWS Backup vault holding every environment's S3 recovery points; environments look it up by name."
  value       = aws_backup_vault.data.name
}
