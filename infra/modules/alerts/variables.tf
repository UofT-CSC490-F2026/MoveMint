variable "name" {
  description = "Resource name prefix, e.g. movemint-dev-chain."
  type        = string
}

variable "state_machine_arn" {
  description = "State machine whose failed, timed-out and aborted executions are alerted."
  type        = string
}

variable "log_group_name" {
  description = "Log group named in the alert, where the failure can be inspected."
  type        = string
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
