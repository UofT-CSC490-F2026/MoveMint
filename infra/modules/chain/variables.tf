variable "environment" {
  description = "Environment used in resource names (dev or prod)."
  type        = string
}

variable "image" {
  description = "Worker image pinned as <foundation repository>@sha256:<digest>."
  type        = string
}

variable "image_repository" {
  description = "The foundation's pipeline image repository; pinned images must come from it."
  type = object({
    arn = string
    url = string
  })
}

variable "cluster_arn" {
  description = "ECS cluster that runs the prepare tasks."
  type        = string
}

variable "subnet_ids" {
  description = "Subnets for the Fargate prepare tasks."
  type        = list(string)
}

variable "security_group_id" {
  description = "Security group for the Fargate prepare tasks."
  type        = string
}

variable "raw_bucket" {
  description = "Name of the raw bucket holding chain and run requests."
  type        = string
}

variable "cleaned_bucket" {
  description = "Name of the cleaned bucket holding success records."
  type        = string
}

variable "workflows" {
  description = "State machine ARNs the chain starts, in order."
  type = object({
    silver   = string
    gold     = string
    training = string
  })
}

variable "log_retention_days" {
  description = "Days to keep prepare-task and state machine logs."
  type        = number
}

variable "alert_emails" {
  description = "Addresses emailed when a chain fails, times out, or is aborted."
  type        = list(string)
  default     = []
}

variable "prepare_timeout_seconds" {
  description = "Time limit for each prepare task, including Fargate startup."
  type        = number
  default     = 900
}

variable "execution_timeout_seconds" {
  description = "Time limit for a whole chain; must cover the silver, gold and training executions it waits on."
  type        = number
  default     = 43200
  validation {
    condition     = var.execution_timeout_seconds >= 3600 && var.execution_timeout_seconds <= 86400
    error_message = "A chain needs 1 to 24 hours."
  }
}
