variable "aws_region" {
  description = "AWS region for this environment."
  type        = string
  default     = "us-east-2"
}

variable "container_image" {
  description = "Clinical-only release pinned as an ECR repository@sha256 digest; null until an image is published."
  type        = string
  default     = null
}

variable "workflow_image" {
  description = "Clinical/YouTube workflow worker release pinned by SHA-256 digest; null skips the workflow."
  type        = string
  default     = null
  validation {
    condition     = var.workflow_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.workflow_image))
    error_message = "Pin workflow_image by SHA-256 digest."
  }
}

variable "alert_emails" {
  description = "Addresses emailed when a workflow execution fails, times out, or is aborted."
  type        = list(string)
  default     = []
}

variable "data_bucket_names" {
  description = "Fixed raw/cleaned bucket names (recovery.auto.tfvars.json), kept if the environment is recreated."
  type        = map(string)
  default     = null
  nullable    = true
}
