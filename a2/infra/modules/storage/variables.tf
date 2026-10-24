variable "environment" {
  description = "Environment used in bucket names and tags."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Environment must be dev or prod."
  }
}

variable "bucket_names" {
  description = "Optional fixed raw/cleaned names retained across a destroy/recreate rehearsal."
  type        = map(string)
  default     = null
  nullable    = true

  validation {
    condition     = var.bucket_names == null || toset(keys(var.bucket_names)) == toset(["raw", "cleaned"])
    error_message = "bucket_names must be null or contain exactly raw and cleaned."
  }
}

