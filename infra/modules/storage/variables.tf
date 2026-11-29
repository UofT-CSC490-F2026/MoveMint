variable "environment" {
  description = "Environment used in bucket names and tags."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Environment must be dev or prod."
  }
}

variable "bucket_names" {
  description = "Optional fixed raw/cleaned names retained across a destroy/recreate or restore."
  type        = map(string)
  default     = null
  nullable    = true

  validation {
    condition     = var.bucket_names == null || toset(keys(var.bucket_names)) == toset(["raw", "cleaned"])
    error_message = "bucket_names must be null or contain exactly raw and cleaned."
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
