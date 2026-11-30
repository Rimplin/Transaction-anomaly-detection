resource "aws_s3_bucket" "data" {
  bucket        = "${var.project_name}-data-${data.aws_caller_identity.current.account_id}-${random_id.suffix.hex}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  cors_rule {
    allowed_headers = ["*"]
    allowed_methods = ["PUT", "GET", "HEAD"]
    allowed_origins = var.allowed_upload_origins
    expose_headers  = ["ETag"]
    max_age_seconds = 3000
  }
}

resource "aws_s3_object" "worker_script" {
  bucket       = aws_s3_bucket.data.id
  key          = "bootstrap/worker.py"
  source       = "${path.module}/../backend/worker/worker.py"
  etag         = filemd5("${path.module}/../backend/worker/worker.py")
  content_type = "text/x-python"
}

resource "aws_s3_object" "worker_requirements" {
  bucket       = aws_s3_bucket.data.id
  key          = "bootstrap/worker-requirements.txt"
  source       = "${path.module}/../backend/worker/requirements.txt"
  etag         = filemd5("${path.module}/../backend/worker/requirements.txt")
  content_type = "text/plain"
}

resource "aws_s3_object" "worker_model" {
  bucket       = aws_s3_bucket.data.id
  key          = "bootstrap/model.zip"
  source       = "${path.module}/../backend/worker/model.zip"
  etag         = try(filemd5("${path.module}/../backend/worker/model.zip"), null)
  content_type = "application/zip"
}

resource "aws_s3_object" "worker_wheelhouse" {
  bucket       = aws_s3_bucket.data.id
  key          = "bootstrap/wheelhouse.zip"
  source       = "${path.module}/../backend/worker/wheelhouse.zip"
  etag         = try(filemd5("${path.module}/../backend/worker/wheelhouse.zip"), null)
  content_type = "application/zip"
}

resource "aws_s3_bucket" "frontend" {
  bucket        = "${var.project_name}-web-${data.aws_caller_identity.current.account_id}-${random_id.suffix.hex}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket                  = aws_s3_bucket.frontend.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "frontend" {
  bucket = aws_s3_bucket.frontend.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}


resource "aws_dynamodb_table" "jobs" {
  name         = "${var.project_name}-jobs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "job_id"

  attribute {
    name = "job_id"
    type = "S"
  }

  attribute {
    name = "job_partition"
    type = "S"
  }

  attribute {
    name = "created_at"
    type = "S"
  }

  global_secondary_index {
    name            = "jobs-by-created"
    hash_key        = "job_partition"
    range_key       = "created_at"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled = true
  }

  tags = {
    Name = "${var.project_name}-jobs"
  }
}
