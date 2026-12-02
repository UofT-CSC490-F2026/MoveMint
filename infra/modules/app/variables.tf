variable "environment" {
  description = "Environment used in resource names (prod for the demo)."
  type        = string
}

variable "vpc_id" {
  description = "The environment's VPC (modules/network)."
  type        = string
}

variable "cidr_block" {
  description = "The VPC's CIDR; the database subnets are carved from it."
  type        = string
}

variable "public_subnet_id" {
  description = "A subnet with an internet route for the API host (one of modules/network's task subnets)."
  type        = string
}

variable "image" {
  description = "API image pinned by digest (api.auto.tfvars, written by publish_api_image.py)."
  type        = string
  validation {
    condition     = can(regex("@sha256:[a-f0-9]{64}$", var.image))
    error_message = "Pin the API image by SHA-256 digest."
  }
}

variable "image_repository_arn" {
  description = "ECR repository the host may pull from."
  type        = string
}

variable "ses_emails" {
  description = "SES email identities: the sender first, then every demo recipient (SES sandbox)."
  type        = list(string)
  validation {
    condition     = length(var.ses_emails) > 0
    error_message = "List at least the sender address."
  }
}

variable "open_sign_up" {
  description = "true lets anyone sign up (free accounts); false, only the ses_emails inboxes. Turn on only once SES has production access: in the sandbox, strangers would never get their code."
  type        = bool
  default     = false
}

variable "offer_free_accounts" {
  description = "true shows \"Create a free account\" even while open_sign_up is false, for a demo: only the ses_emails inboxes get past the email step; anyone else is told sign-up isn't open. open_sign_up implies it."
  type        = bool
  default     = false
}

variable "backup_vault_name" {
  description = "Vault for the /data volume's daily backups (the foundation's)."
  type        = string
}

variable "teardown" {
  description = "true turns off deletion protection so the next plan can remove the app (see the teardown notes)."
  type        = bool
  default     = false
}

variable "final_snapshot_name" {
  description = "Name of the RDS snapshot taken when the database is destroyed. null = <name>-app-final. Must not exist yet."
  type        = string
  default     = null
}

variable "restore_db_snapshot" {
  description = "RDS snapshot to create the database from (restore only, e.g. the teardown's <name>-app-final). null = an empty database."
  type        = string
  default     = null
}

variable "restore_data_snapshot" {
  description = "EBS snapshot (an AWS Backup recovery point of /data, snap-...) to create the /data volume from. null = an empty volume."
  type        = string
  default     = null
}

variable "instance_type" {
  description = "API host size; t4g.small has the 2 GB the model and pipeline need."
  type        = string
  default     = "t4g.small"
}

variable "log_retention_days" {
  description = "CloudWatch retention for the API's logs."
  type        = number
  default     = 30
}

variable "backup_retention_days" {
  description = "How long the /data volume's daily backups are kept."
  type        = number
  default     = 14
}
