variable "environment" {
  description = "Environment used in bucket names and tags."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Environment must be dev or prod."
  }
}


variable "incomplete_upload_days" {
  description = "Days before unfinished multipart uploads are aborted in both buckets."
  type        = number
  default     = 7
  validation {
    condition     = var.incomplete_upload_days >= 1
    error_message = "Incomplete upload retention must be at least one day."
  }
}

variable "cleaned_noncurrent_version_days" {
  description = "Days an overwritten or deleted cleaned object version stays recoverable."
  type        = number
  default     = 90
  validation {
    condition     = var.cleaned_noncurrent_version_days >= 30
    error_message = "Keep superseded cleaned versions recoverable for at least 30 days."
  }
}
