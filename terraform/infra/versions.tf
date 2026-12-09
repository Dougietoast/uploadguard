terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }

  # Remote state: Terraform's memory of what it built lives in S3, not on one
  # laptop, so GitHub Actions and you share the same state.
  # The bucket name and region are supplied at init time:
  #   terraform init -backend-config="bucket=<state bucket>" -backend-config="region=<region>"
  backend "s3" {
    key          = "uploadguard/terraform.tfstate"
    use_lockfile = true # S3-native lock so two deploys can't run at once
    encrypt      = true
  }
}

provider "aws" {
  region = var.aws_region

  # Every resource gets these tags automatically (helps find/cost-track things).
  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "Terraform"
      Stack     = "infra"
      Course    = "IT 3200"
    }
  }
}
