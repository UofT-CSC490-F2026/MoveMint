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

variable "alert_emails" {
  description = "Addresses emailed when an execution fails, times out, or is aborted."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for email in var.alert_emails : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", email))])
    error_message = "Each alert address must be an email address."
  }
}

variable "task_cpu" {
  description = "Fargate CPU units for each stage task."
  type        = number
  default     = 1024
  validation {
    condition     = contains([256, 512, 1024, 2048, 4096, 8192, 16384], var.task_cpu)
    error_message = "Use a Fargate CPU size: 256, 512, 1024, 2048, 4096, 8192, or 16384."
  }
}

variable "task_memory_mib" {
  description = "Fargate memory for each stage task; 2 to 8 times task_cpu, as Fargate allows."
  type        = number
  default     = 4096
  validation {
    condition     = var.task_memory_mib >= 2 * var.task_cpu && var.task_memory_mib <= 8 * var.task_cpu
    error_message = "Fargate memory must be between 2 and 8 times the CPU units (MiB)."
  }
}

variable "ephemeral_storage_gib" {
  description = "Task scratch storage for staged sources and videos; null keeps Fargate's 20 GiB default."
  type        = number
  default     = null
  validation {
    condition     = var.ephemeral_storage_gib == null ? true : var.ephemeral_storage_gib >= 21 && var.ephemeral_storage_gib <= 200
    error_message = "Fargate ephemeral storage must be 21 to 200 GiB, or null for the default."
  }
}

variable "stage_timeout_seconds" {
  description = "Per-attempt time limit for each stage task, including Fargate startup."
  type        = object({ process = number, verify = number, record = number })
  default     = { process = 1200, verify = 1200, record = 600 }
  validation {
    condition     = alltrue([for seconds in values(var.stage_timeout_seconds) : seconds >= 60])
    error_message = "Each stage needs at least 60 seconds, including Fargate startup."
  }
}

variable "execution_timeout_seconds" {
  description = "Time limit for a whole execution; must fit both attempts of every stage."
  type        = number
  default     = 7200
}

variable "name" {
  description = "State machine suffix: movemint-<environment>-<name>. The silver workflow keeps \"pipeline\"."
  type        = string
  default     = "pipeline"
}

variable "log_name" {
  description = "Log group prefix: /movemint/<environment>/<log_name>[-worker]."
  type        = string
  default     = "workflow"
}

variable "datasets" {
  description = "Request datasets this state machine accepts; processing may write only their output folders."
  type        = list(string)
  default     = ["clinical", "youtube", "rehab24", "kinecal", "kinecal_fallers", "single_leg_balance", "tandem_stance", "semi_tandem_stance", "standing_straight_leg_raise", "shoulder_abduction"]
  validation {
    condition     = length(var.datasets) > 0 && alltrue([for dataset in var.datasets : contains(["clinical", "youtube", "rehab24", "kinecal", "kinecal_fallers", "gold", "frontend", "training", "single_leg_balance", "tandem_stance", "semi_tandem_stance", "standing_straight_leg_raise", "shoulder_abduction", "exercise_gold"], dataset)])
    error_message = "Datasets must be a nonempty subset of the supported silver, gold, exercise_gold, frontend and training request types."
  }
}

variable "run_prefix" {
  description = "Run-ID prefix that scopes this workflow's writes (gold-, exercise-gold-, frontend- or train-). Empty allows any run."
  type        = string
  default     = ""
}
