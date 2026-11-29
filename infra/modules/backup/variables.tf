variable "environment" {
  description = "Environment used in resource names (dev or prod)."
  type        = string
}

variable "vault_name" {
  description = "Foundation backup vault that keeps recovery points after this environment is destroyed."
  type        = string
}

variable "bucket_arns" {
  description = "Versioned S3 buckets to back up (the environment's raw and cleaned buckets)."
  type        = list(string)
  validation {
    condition     = length(var.bucket_arns) > 0 && alltrue([for arn in var.bucket_arns : startswith(arn, "arn:aws:s3:::")])
    error_message = "Back up at least one bucket, given by its S3 ARN."
  }
}

variable "schedule" {
  description = "AWS Backup cron expression (UTC) for the daily snapshot."
  type        = string
  default     = "cron(0 5 * * ? *)"
}

variable "retention_days" {
  description = "Days each recovery point is kept before AWS Backup deletes it."
  type        = number
  validation {
    condition     = var.retention_days >= 1
    error_message = "Keep recovery points for at least one day."
  }
}
