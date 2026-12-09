# -----------------------------------------------------------------------------
# UploadGuard infrastructure
#
#   incoming bucket --(upload event)--> Lambda validator --> processed bucket
#                                            |                (clean/ quarantine/
#                                            v                 duplicates/ reports/)
#                                    DynamoDB hash table
#                                    CloudWatch Logs
# -----------------------------------------------------------------------------

data "aws_caller_identity" "current" {}

locals {
  account_id    = data.aws_caller_identity.current.account_id
  function_name = "${var.project_name}-validator"
}

# ---------- Storage ----------

# Where users drop files. Files only live here for a few seconds.
module "incoming_bucket" {
  source = "../modules/secure-bucket"
  name   = "${var.project_name}-incoming-${local.account_id}"
}

# Where results end up, sorted into folders, plus a JSON report per file.
module "processed_bucket" {
  source     = "../modules/secure-bucket"
  name       = "${var.project_name}-processed-${local.account_id}"
  versioning = true
}

# Fingerprint (SHA-256) index used to spot duplicate files.
# On-demand billing = pay per request, $0 when idle.
resource "aws_dynamodb_table" "file_hashes" {
  name         = "${var.project_name}-file-hashes"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sha256"

  attribute {
    name = "sha256"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }
}

# ---------- Logging ----------

# Created by Terraform (instead of automatically by Lambda) so we control how
# long logs are kept, and so the function doesn't need permission to create log groups.
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.log_retention_days
}

# ---------- Compute ----------

# Zip up the Python code in src/ - this is the "build" step for Lambda.
data "archive_file" "lambda_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../../src"
  output_path = "${path.module}/build/lambda.zip"

  # Leave out Python's cache files, so a zip built on your laptop (after
  # running tests) is byte-for-byte the same as one built by the pipeline.
  excludes = ["__pycache__/**", "**/*.pyc"]
}

resource "aws_lambda_function" "validator" {
  function_name = local.function_name
  description   = "Validates files uploaded to the incoming bucket"
  role          = aws_iam_role.lambda.arn

  runtime     = "python3.13"
  handler     = "lambda_function.lambda_handler"
  timeout     = 30
  memory_size = 256

  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256 # redeploy only when code changes

  # Settings the code reads - no names are hard-coded in Python.
  environment {
    variables = {
      PROCESSED_BUCKET    = module.processed_bucket.id
      HASH_TABLE          = aws_dynamodb_table.file_hashes.name
      MAX_FILE_SIZE_BYTES = tostring(var.max_file_size_mb * 1024 * 1024)
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy.lambda,
  ]
}

# ---------- Event trigger ----------

# Resource-based permission: lets S3 (only from the incoming bucket, only in
# this account) invoke the function.
resource "aws_lambda_permission" "allow_incoming_bucket" {
  statement_id   = "AllowInvokeFromIncomingBucket"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.validator.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = module.incoming_bucket.arn
  source_account = local.account_id
}

# "When a file is created in the incoming bucket, call the function."
resource "aws_s3_bucket_notification" "incoming" {
  bucket = module.incoming_bucket.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.validator.arn
    events              = ["s3:ObjectCreated:*"]
  }

  depends_on = [aws_lambda_permission.allow_incoming_bucket]
}
