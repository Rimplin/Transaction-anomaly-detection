output "aws_region" {
  value = var.aws_region
}

output "api_url" {
  value = aws_apigatewayv2_api.http.api_endpoint
}

output "data_bucket" {
  value = aws_s3_bucket.data.id
}

output "frontend_bucket" {
  value = aws_s3_bucket.frontend.id
}

output "cloudfront_url" {
  value = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

output "cloudfront_distribution_id" {
  value = aws_cloudfront_distribution.frontend.id
}

output "worker_instance_id" {
  value = aws_instance.worker.id
}

output "api_lambda_log_group" {
  value = aws_cloudwatch_log_group.api.name
}

output "processing_lambda_log_group" {
  value = aws_cloudwatch_log_group.processor.name
}

output "jobs_table_name" {
  value = aws_dynamodb_table.jobs.name
}
