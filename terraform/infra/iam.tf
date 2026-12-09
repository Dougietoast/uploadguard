# -----------------------------------------------------------------------------
# Identity for the Lambda function (least privilege)
#
# The function gets an IAM ROLE, not a user with access keys. AWS hands it
# short-lived credentials automatically every time it runs.
#
# Its custom policy allows exactly what the code does - nothing more:
#   - read + delete files in the INCOMING bucket
#   - write files in the PROCESSED bucket
#   - read + write items in the ONE DynamoDB table
#   - write logs to its ONE log group
# It cannot list buckets, touch other tables, or change any settings.
# -----------------------------------------------------------------------------

# Trust policy: only the Lambda service may assume this role.
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Name starts with "<project>-app-" - the only role names the deploy role may manage.
resource "aws_iam_role" "lambda" {
  name               = "${var.project_name}-app-validator"
  description        = "Least-privilege role for the ${local.function_name} Lambda function"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "lambda_permissions" {
  statement {
    sid       = "ReadAndRemoveUploads"
    actions   = ["s3:GetObject", "s3:DeleteObject"]
    resources = ["${module.incoming_bucket.arn}/*"]
  }

  statement {
    sid       = "WriteResults"
    actions   = ["s3:PutObject"]
    resources = ["${module.processed_bucket.arn}/*"]
  }

  statement {
    sid       = "DuplicateLookups"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [aws_dynamodb_table.file_hashes.arn]
  }

  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "${var.project_name}-validator-permissions"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda_permissions.json
}
