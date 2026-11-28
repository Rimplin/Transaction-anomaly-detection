variable "aws_region" {
  description = "AWS region in which regional resources will be created."
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "transaction-anomaly"
}

variable "environment" {
  type    = string
  default = "demo"
}

variable "vpc_cidr" {
  type    = string
  default = "10.0.0.0/16"
}

variable "public_subnet_cidr" {
  type    = string
  default = "10.0.1.0/24"
}

variable "private_subnet_cidr" {
  type    = string
  default = "10.0.2.0/24"
}

variable "worker_instance_type" {
  description = "Small instance for the coursework demo. Increase for larger CSVs."
  type        = string
  default     = "t3.small"
}

variable "allowed_upload_origins" {
  description = "Browser origins allowed to upload to S3. Keep * only for a throwaway demo."
  type        = list(string)
  default     = ["*"]
}

variable "fraud_threshold" {
  description = "Hugging Face Random Forest fraud-score threshold. The model card default is 0.57."
  type        = number
  default     = 0.57

  validation {
    condition     = var.fraud_threshold > 0 && var.fraud_threshold <= 1
    error_message = "fraud_threshold must be greater than 0 and at most 1."
  }
}
