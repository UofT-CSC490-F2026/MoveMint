variable "environment" {
  description = "Environment used in resource names (dev or prod)."
  type        = string
}

variable "image" {
  description = "Worker image pinned as <foundation repository>@sha256:<digest>."
  type        = string
}

variable "cluster_arn" {
  description = "ECS cluster that runs the stage tasks."
  type        = string
}

variable "subnet_ids" {
  description = "Subnets for the Fargate stage tasks."
  type        = list(string)
}

variable "security_group_id" {
  description = "Security group for the Fargate stage tasks."
  type        = string
}

variable "raw_bucket" {
  description = "Name of the raw bucket holding uploaded sources and run manifests."
  type        = string
}

variable "cleaned_bucket" {
  description = "Name of the cleaned bucket receiving attempts and success records."
  type        = string
}

variable "log_retention_days" {
  description = "Days to keep worker and state machine logs."
  type        = number
}
