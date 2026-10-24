variable "environment" {
  description = "Environment used in resource names (dev or prod)."
  type        = string
}

variable "cidr_block" {
  description = "VPC CIDR; each environment needs a distinct range."
  type        = string
}
