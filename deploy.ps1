
$ErrorActionPreference = "Stop"

# Project directories
$ROOT_DIR = $PSScriptRoot
$TERRAFORM_DIR = Join-Path $ROOT_DIR "terraform"
$FRONTEND_DIR = Join-Path $ROOT_DIR "frontend"

Write-Host "======================================"
Write-Host "       Starting Deployment"
Write-Host "======================================"

# 1. Apply Terraform
Write-Host "`n[1/5] Applying Terraform configuration..."

terraform "-chdir=$TERRAFORM_DIR" apply @args

if ($LASTEXITCODE -ne 0) {
    throw "Terraform apply failed."
}

# 2. Retrieve Terraform outputs
Write-Host "`n[2/5] Retrieving AWS resource information..."

$BUCKET = terraform "-chdir=$TERRAFORM_DIR" output -raw frontend_bucket

if ($LASTEXITCODE -ne 0) {
    throw "Failed to retrieve frontend bucket."
}

$DISTRIBUTION_ID = terraform "-chdir=$TERRAFORM_DIR" output -raw cloudfront_distribution_id

if ($LASTEXITCODE -ne 0) {
    throw "Failed to retrieve CloudFront distribution ID."
}

$API_URL = terraform "-chdir=$TERRAFORM_DIR" output -raw api_url
if ($LASTEXITCODE -ne 0) {
    throw "Failed to retrieve API Gateway URL."
}

$WORKER_ID = terraform "-chdir=$TERRAFORM_DIR" output -raw worker_instance_id
if ($LASTEXITCODE -ne 0) {
    throw "Failed to retrieve worker instance ID."
}

$AWS_REGION = terraform "-chdir=$TERRAFORM_DIR" output -raw aws_region
if ($LASTEXITCODE -ne 0) {
    throw "Failed to retrieve AWS region."
}

if ([string]::IsNullOrWhiteSpace($API_URL) -or $API_URL -eq "null") {
    throw "Terraform returned an empty api_url output."
}
$API_URL = $API_URL.TrimEnd([char]'/') + "/"

Write-Host "Frontend bucket: $BUCKET"
Write-Host "CloudFront distribution: $DISTRIBUTION_ID"
Write-Host "API Gateway URL: $API_URL"

Write-Host "`nWaiting for EC2 worker $WORKER_ID to come Online in Systems Manager..."
$WORKER_ONLINE = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    $WORKER_STATUS = aws ssm describe-instance-information `
        --region $AWS_REGION `
        --filters "Key=InstanceIds,Values=$WORKER_ID" `
        --query 'InstanceInformationList[0].PingStatus' `
        --output text

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to check the worker's Systems Manager status."
    }

    if ($WORKER_STATUS.Trim() -eq "Online") {
        $WORKER_ONLINE = $true
        break
    }
    Start-Sleep -Seconds 10
}
if (-not $WORKER_ONLINE) {
    throw "EC2 worker did not become Online in Systems Manager within 10 minutes. Check cloud-init logs, the instance profile, network, and SSM Agent."
}

# 3. Build React frontend
Write-Host "`n[3/5] Configuring and building React frontend..."

Set-Content -Path (Join-Path $FRONTEND_DIR ".env") -Value "VITE_API_BASE_URL=$API_URL" -Encoding ascii
Write-Host "Updated $(Join-Path $FRONTEND_DIR '.env')"
Set-Location $FRONTEND_DIR

npm run build

if ($LASTEXITCODE -ne 0) {
    throw "Frontend build failed."
}

# 4. Upload frontend to S3
Write-Host "`n[4/5] Uploading frontend to S3..."

aws s3 sync dist/ "s3://$BUCKET" --delete

if ($LASTEXITCODE -ne 0) {
    throw "S3 upload failed."
}

# 5. Invalidate CloudFront
Write-Host "`n[5/5] Invalidating CloudFront cache..."

aws cloudfront create-invalidation `
    --distribution-id "$DISTRIBUTION_ID" `
    --paths "/*"

if ($LASTEXITCODE -ne 0) {
    throw "CloudFront invalidation failed."
}

Write-Host "`n======================================"
Write-Host "       Deployment Successful!"
Write-Host "======================================"
