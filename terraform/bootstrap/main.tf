# -----------------------------------------------------------------------------
# BOOTSTRAP - run once, from your own machine, with your own AWS login.
#
# Creates the three things the pipeline needs before it can run by itself:
#   1. An S3 bucket to hold Terraform's remote state
#   2. Trust between AWS and GitHub (OIDC identity provider)
#   3. A deploy role GitHub Actions can assume - with permissions limited to
#      this project's resources only
# -----------------------------------------------------------------------------

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  prefix     = var.project_name

  state_bucket_name = "${local.prefix}-tfstate-${local.account_id}"

  # These names must match what terraform/infra creates.
  app_bucket_arns = [
    "arn:aws:s3:::${local.prefix}-incoming-${local.account_id}",
    "arn:aws:s3:::${local.prefix}-processed-${local.account_id}",
  ]

  # Which GitHub workflow runs may log in as the deploy role.
  github_subjects = compact([
    "repo:${var.github_owner}/${var.github_repo}:ref:refs/heads/${var.github_branch}",
    var.github_owner_id == "" ? "" : "repo:${var.github_owner}@${var.github_owner_id}/${var.github_repo}@*:ref:refs/heads/${var.github_branch}",
  ])
}

# 1. Remote state bucket (versioned so a bad apply can be rolled back)
module "state_bucket" {
  source     = "../modules/secure-bucket"
  name       = local.state_bucket_name
  versioning = true
}

# 2. OIDC identity provider: tells AWS to trust login tokens issued by GitHub Actions.
#    No passwords or access keys are ever stored in GitHub.
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# 3a. Trust policy = WHO may use the deploy role.
data "aws_iam_policy_document" "github_trust" {
  statement {
    sid     = "GitHubActionsOnMainBranch"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    # The token must be meant for AWS STS...
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # ...and must come from THIS repo, on THIS branch. Forks, other repos,
    # and other branches are rejected.
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.github_subjects
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  name                 = "${local.prefix}-github-deploy"
  description          = "Assumed by GitHub Actions (OIDC) to deploy ${local.prefix}"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = 3600
}

# 3b. Permissions policy = WHAT the deploy role may do.
#     Every statement is limited to resources named with this project's prefix.
data "aws_iam_policy_document" "github_deploy" {
  # Read/write Terraform state (and its lock file) - nothing else in that bucket.
  statement {
    sid       = "TerraformStateList"
    actions   = ["s3:ListBucket"]
    resources = [module.state_bucket.arn]
  }

  statement {
    sid       = "TerraformStateObjects"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${module.state_bucket.arn}/${local.prefix}/*"]
  }

  # Manage the two app buckets (create/configure them, and upload test files).
  statement {
    sid       = "AppBuckets"
    actions   = ["s3:*"]
    resources = concat(local.app_bucket_arns, [for arn in local.app_bucket_arns : "${arn}/*"])
  }

  statement {
    sid       = "AppLambda"
    actions   = ["lambda:*"]
    resources = ["arn:aws:lambda:${var.aws_region}:${local.account_id}:function:${local.prefix}-*"]
  }

  statement {
    sid       = "AppDynamoDB"
    actions   = ["dynamodb:*"]
    resources = ["arn:aws:dynamodb:${var.aws_region}:${local.account_id}:table/${local.prefix}-*"]
  }

  statement {
    sid       = "AppLogGroup"
    actions   = ["logs:*"]
    resources = ["arn:aws:logs:${var.aws_region}:${local.account_id}:log-group:/aws/lambda/${local.prefix}-*"]
  }

  # Listing log groups can't be limited to a name in IAM; it's read-only.
  statement {
    sid       = "DescribeLogGroups"
    actions   = ["logs:DescribeLogGroups"]
    resources = ["*"]
  }

  # Manage ONLY roles named <prefix>-app-*. The deploy role's own name
  # (<prefix>-github-deploy) does NOT match, so it can't edit itself.
  statement {
    sid = "AppRoles"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRole",
      "iam:GetRole",
      "iam:UpdateRole",
      "iam:UpdateAssumeRolePolicy",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:ListRoleTags",
      "iam:PutRolePolicy",
      "iam:GetRolePolicy",
      "iam:DeleteRolePolicy",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole",
    ]
    resources = ["arn:aws:iam::${local.account_id}:role/${local.prefix}-app-*"]
  }

  # Allow handing the app role to Lambda - and only to Lambda.
  statement {
    sid       = "PassAppRoleToLambda"
    actions   = ["iam:PassRole"]
    resources = ["arn:aws:iam::${local.account_id}:role/${local.prefix}-app-*"]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  name   = "${local.prefix}-deploy-permissions"
  role   = aws_iam_role.github_deploy.id
  policy = data.aws_iam_policy_document.github_deploy.json
}
