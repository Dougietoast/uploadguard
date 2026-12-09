output "incoming_bucket" {
  description = "Upload files here."
  value       = module.incoming_bucket.id
}

output "processed_bucket" {
  description = "Results: clean/, quarantine/, duplicates/, reports/."
  value       = module.processed_bucket.id
}

output "hash_table" {
  description = "DynamoDB table of file fingerprints."
  value       = aws_dynamodb_table.file_hashes.name
}

output "lambda_function" {
  value = aws_lambda_function.validator.function_name
}

output "lambda_role_arn" {
  value = aws_iam_role.lambda.arn
}

output "log_group" {
  description = "Tail with: aws logs tail <log_group> --follow"
  value       = aws_cloudwatch_log_group.lambda.name
}
