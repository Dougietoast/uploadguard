variable "name" {
  description = "Globally unique bucket name."
  type        = string
}

variable "versioning" {
  description = "Keep previous versions of objects."
  type        = bool
  default     = false
}

variable "force_destroy" {
  description = "Allow terraform destroy to delete the bucket even if it still has files."
  type        = bool
  default     = true
}

variable "noncurrent_version_days" {
  description = "Days to keep old (overwritten/deleted) object versions when versioning is on."
  type        = number
  default     = 30
}
