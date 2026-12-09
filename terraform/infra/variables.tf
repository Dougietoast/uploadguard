variable "aws_region" {
  description = "AWS region. Must match the bootstrap stack."
  type        = string
  default     = "us-west-2"
}

variable "project_name" {
  description = "Name prefix for all resources. Must match the bootstrap stack."
  type        = string
  default     = "uploadguard"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.project_name))
    error_message = "Use 3-20 lowercase letters, numbers or dashes."
  }
}

variable "max_file_size_mb" {
  description = "Files larger than this are quarantined without being downloaded."
  type        = number
  default     = 10

  validation {
    condition     = var.max_file_size_mb >= 1 && var.max_file_size_mb <= 100
    error_message = "Pick a limit between 1 and 100 MB."
  }
}

variable "log_retention_days" {
  description = "How long CloudWatch keeps the function's logs."
  type        = number
  default     = 14
}
