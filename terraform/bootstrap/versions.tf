terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # No backend block: bootstrap keeps its state in a local file
  # (terraform.tfstate in this folder). It's the "chicken and egg" step that
  # creates the remote state bucket everything else uses. Don't delete that
  # local file until you've run `terraform destroy` here at the very end.
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "Terraform"
      Stack     = "bootstrap"
      Course    = "IT 3200"
    }
  }
}
