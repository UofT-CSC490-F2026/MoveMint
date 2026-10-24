output "state_bucket" {
  description = "Bucket holding every environment's Terraform state."
  value       = aws_s3_bucket.persistent["state"].id
}

output "recovery_bucket" {
  description = "Bucket holding hash-verified data snapshots."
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
