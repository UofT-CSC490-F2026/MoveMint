variable "budget_emails" {
  description = "Addresses emailed when account spend nears or exceeds the monthly budget; empty creates no budget."
  type        = list(string)
  default     = []
}

variable "monthly_budget_usd" {
  description = "Monthly AWS spend limit, in US dollars, for the whole account (dev, prod and foundation)."
  type        = number
  default     = 25
  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "The monthly budget must be positive."
  }
}
