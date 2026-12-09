output "state_bucket" {
  description = "S3 bucket that stores the infra stack's Terraform state."
  value       = module.state_bucket.id
}

output "deploy_role_arn" {
  description = "Role GitHub Actions assumes through OIDC."
  value       = aws_iam_role.github_deploy.arn
}

output "aws_region" {
  value = var.aws_region
}

# Copy/paste helper: these are the only settings GitHub needs.
# They are plain variables, not secrets - none of them is a password.
output "github_setup_commands" {
  description = "Run these from the repo folder to give the pipeline its settings."
  value       = <<-EOT
    gh variable set AWS_REGION      --body "${var.aws_region}"
    gh variable set AWS_ROLE_ARN    --body "${aws_iam_role.github_deploy.arn}"
    gh variable set TF_STATE_BUCKET --body "${module.state_bucket.id}"
  EOT
}
