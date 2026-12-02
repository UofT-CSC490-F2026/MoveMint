variable "aws_region" {
  description = "AWS region for this environment."
  type        = string
  default     = "us-east-2"
}

variable "workflow_image" {
  description = "Workflow worker release pinned by SHA-256 digest; null skips the workflows."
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

variable "api_image" {
  description = "API release pinned by SHA-256 digest (api.auto.tfvars); null skips the web app."
  type        = string
  default     = null
  validation {
    condition     = var.api_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.api_image))
    error_message = "Pin api_image by SHA-256 digest."
  }
}

variable "app_ses_emails" {
  description = "SES identities for the web app: sender first, then demo recipients. Keep in app.local.auto.tfvars."
  type        = list(string)
  default     = []
}

variable "app_open_sign_up" {
  description = "true lets anyone make a free account; false, only app_ses_emails. Only after SES production access (DEPLOYMENT.md, Who is in the app)."
  type        = bool
  default     = false
}

variable "app_offer_free_accounts" {
  description = "true shows \"Create a free account\" while sign-up stays invite-only (app_open_sign_up false): for a demo, only app_ses_emails get past the email step. Frontend only; app_open_sign_up implies it."
  type        = bool
  default     = false
}

variable "app_final_snapshot_name" {
  description = "Teardown: a new name for the database's final snapshot, e.g. movemint-prod-app-final-2026-12-31."
  type        = string
  default     = null
}

variable "app_restore_db_snapshot" {
  description = "Restore only: RDS snapshot to recreate the app database from (the teardown's final snapshot)."
  type        = string
  default     = null
}

variable "app_restore_data_snapshot" {
  description = "Restore only: EBS snapshot (snap-..., an AWS Backup recovery point) to recreate /data from."
  type        = string
  default     = null
}

variable "app_teardown" {
  description = "true turns off the web app's deletion protection, ready for removal."
  type        = bool
  default     = false
}

variable "ci_plan_repository" {
  description = "GitHub owner@id/name@id (the repo uses immutable OIDC subjects) whose prod-plan environment may use the read-only plan role (ci.tf); null removes it."
  type        = string
  default     = "UofT-CSC490-F2026@312194999/MoveMint@1386452503"
}
