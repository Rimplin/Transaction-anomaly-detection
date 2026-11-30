$ErrorActionPreference = "Stop"

$ROOT_DIR = $PSScriptRoot
$TERRAFORM_DIR = Join-Path $ROOT_DIR "terraform"
$FRONTEND_DIR = Join-Path $ROOT_DIR "frontend"

function Get-TerraformOutput {
    param([Parameter(Mandatory = $true)][string]$Name)

    $value = & terraform "-chdir=$TERRAFORM_DIR" output -raw $Name
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to retrieve Terraform output '$Name'."
    }
    return ($value -join "").Trim()
}

Write-Host "======================================"
Write-Host "       Starting Deployment"
Write-Host "======================================"

Write-Host "`nPreparing local EC2 worker assets..."
$PYTHON = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $PYTHON (Join-Path $ROOT_DIR "scripts/prepare_worker_assets.py")
if ($LASTEXITCODE -ne 0) {
    throw "Failed to prepare the local worker model and dependency assets."
}

Write-Host "`n[1/5] Applying Terraform configuration..."
& terraform "-chdir=$TERRAFORM_DIR" apply @args
if ($LASTEXITCODE -ne 0) {
    throw "Terraform apply failed."
}

Write-Host "`n[2/5] Retrieving AWS resource information..."
$BUCKET = Get-TerraformOutput "frontend_bucket"
$DISTRIBUTION_ID = Get-TerraformOutput "cloudfront_distribution_id"
$API_URL = Get-TerraformOutput "api_url"
$WORKER_ID = Get-TerraformOutput "worker_instance_id"
$AWS_REGION = Get-TerraformOutput "aws_region"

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
    $WORKER_STATUS = & aws ssm describe-instance-information `
        --region $AWS_REGION `
        --filters "Key=InstanceIds,Values=$WORKER_ID" `
        --query 'InstanceInformationList[0].PingStatus' `
        --output text

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to check the worker's Systems Manager status."
    }
    if (($WORKER_STATUS -join "").Trim() -eq "Online") {
        $WORKER_ONLINE = $true
        break
    }
    Start-Sleep -Seconds 10
}
if (-not $WORKER_ONLINE) {
    throw "EC2 worker did not become Online in Systems Manager within 10 minutes. Check cloud-init logs, the instance profile, network, and SSM Agent."
}

Write-Host "`n[3/5] Configuring and building React frontend..."
$ENV_FILE = Join-Path $FRONTEND_DIR ".env"
Set-Content -Path $ENV_FILE -Value "VITE_API_BASE_URL=$API_URL" -Encoding ascii
Write-Host "Updated $ENV_FILE"
Push-Location $FRONTEND_DIR
try {
    npm ci
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend dependency installation failed."
    }

    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed."
    }
}
finally {
    Pop-Location
}

Write-Host "`n[4/5] Uploading frontend to S3..."
aws s3 sync (Join-Path $FRONTEND_DIR "dist/") "s3://$BUCKET" --delete
if ($LASTEXITCODE -ne 0) {
    throw "Frontend upload failed."
}

Write-Host "`n[5/5] Invalidating CloudFront cache..."
aws cloudfront create-invalidation `
    --distribution-id $DISTRIBUTION_ID `
    --paths "/*"
if ($LASTEXITCODE -ne 0) {
    throw "CloudFront invalidation failed."
}

Write-Host "`n======================================"
Write-Host "       Deployment Successful!"
Write-Host "======================================"
