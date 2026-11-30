#!/bin/bash

set -euo pipefail

# Project directories
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOFU_DIR="$ROOT_DIR/terraform"
FRONTEND_DIR="$ROOT_DIR/frontend"

echo "======================================"
echo "       Starting Deployment"
echo "======================================"

# Prepare the pinned model and offline wheels on the deployment machine.
echo ""
echo "Preparing local EC2 worker assets..."
PYTHON="${PYTHON:-python3}"
"$PYTHON" "$ROOT_DIR/scripts/prepare_worker_assets.py"

# 1. Apply OpenTofu configuration
echo ""
echo "[1/5] Applying OpenTofu configuration..."

tofu -chdir="$TOFU_DIR" apply "$@"

# 2. Retrieve OpenTofu outputs
echo ""
echo "[2/5] Retrieving AWS resource information..."

BUCKET="$(tofu -chdir="$TOFU_DIR" output -raw frontend_bucket)"
DISTRIBUTION_ID="$(tofu -chdir="$TOFU_DIR" output -raw cloudfront_distribution_id)"
API_URL="$(tofu -chdir="$TOFU_DIR" output -raw api_url)"
WORKER_ID="$(tofu -chdir="$TOFU_DIR" output -raw worker_instance_id)"
AWS_REGION="$(tofu -chdir="$TOFU_DIR" output -raw aws_region)"

if [[ -z "$API_URL" || "$API_URL" == "null" ]]; then
    echo "Error: OpenTofu returned an empty api_url output." >&2
    exit 1
fi
# Normalize the API endpoint so frontend requests can append paths safely.
API_URL="${API_URL%/}/"

echo "Frontend bucket: $BUCKET"
echo "CloudFront distribution: $DISTRIBUTION_ID"
echo "API Gateway URL: $API_URL"

# Do not advertise the app as ready until Systems Manager recognizes the worker.
echo ""
echo "Waiting for EC2 worker $WORKER_ID to come Online in Systems Manager..."
WORKER_STATUS=""
for attempt in $(seq 1 60); do
    WORKER_STATUS="$(aws ssm describe-instance-information \
        --region "$AWS_REGION" \
        --filters "Key=InstanceIds,Values=$WORKER_ID" \
        --query 'InstanceInformationList[0].PingStatus' \
        --output text)"
    if [[ "$WORKER_STATUS" == "Online" ]]; then
        break
    fi
    sleep 10
done
if [[ "$WORKER_STATUS" != "Online" ]]; then
    echo "Error: EC2 worker did not become Online in Systems Manager within 10 minutes." >&2
    echo "Check /var/log/cloud-init-output.log and the worker instance profile, network, and SSM Agent." >&2
    exit 1
fi

# 3. Configure and build React frontend
echo ""
echo "[3/5] Configuring and building React frontend..."

# Vite reads frontend/.env at build time. This file is gitignored and is
# regenerated on every deployment from the current OpenTofu output.
printf 'VITE_API_BASE_URL=%s\n' "$API_URL" > "$FRONTEND_DIR/.env"
echo "Updated $FRONTEND_DIR/.env"
cd "$FRONTEND_DIR"
npm ci
npm run build

# 4. Upload frontend to S3
echo ""
echo "[4/5] Uploading frontend to S3..."

aws s3 sync dist/ "s3://$BUCKET" --delete

# 5. Invalidate CloudFront
echo ""
echo "[5/5] Invalidating CloudFront cache..."

aws cloudfront create-invalidation \
    --distribution-id "$DISTRIBUTION_ID" \
    --paths "/*"

echo ""
echo "======================================"
echo "       Deployment Successful!"
echo "======================================"
