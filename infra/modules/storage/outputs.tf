output "bucket_names" {
  description = "Bucket names indexed by raw and cleaned."
  value       = { for layer, bucket in aws_s3_bucket.data : layer => bucket.id }
}

output "bucket_arns" {
  description = "Bucket ARNs for future task-role policies."
  value       = { for layer, bucket in aws_s3_bucket.data : layer => bucket.arn }
}

output "bucket_uris" {
  description = "S3 locations for pipeline configuration."
  value       = { for layer, bucket in aws_s3_bucket.data : layer => "s3://${bucket.id}" }
}

