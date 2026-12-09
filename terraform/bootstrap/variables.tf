variable "aws_region" {
  description = "AWS region for everything. Must match terraform/infra."
  type        = string
  default     = "us-west-2"
}

variable "project_name" {
  description = "Name prefix for all resources. Must match terraform/infra (the deploy role is only allowed to touch resources with this prefix)."
  type        = string
  default     = "uploadguard"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.project_name))
    error_message = "Use 3-20 lowercase letters, numbers or dashes."
  }
}

variable "github_owner" {
  description = "GitHub user or organization that owns the repo."
  type        = string
  default     = "Dougietoast"
}

variable "github_repo" {
  description = "GitHub repository name (without the owner)."
  type        = string
  default     = "uploadguard"
}

variable "github_branch" {
  description = "Only workflows running on this branch may deploy."
  type        = string
  default     = "main"
}

variable "github_owner_id" {
  description = <<-EOT
    Numeric GitHub user ID. Some accounts send OIDC subjects that include
    numeric IDs (repo:owner@ID/repo@ID:ref:...). Setting this allows that
    format too. Find yours with: gh api users/<owner> --jq .id
    Leave empty ("") to allow only the classic repo:owner/repo:... format.
  EOT
  type        = string
  default     = "194025287"
}
