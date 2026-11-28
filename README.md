# Cloud-Based Credit Card Fraud Detection

A deployable AWS/Terraform + React project that scores transaction CSV files with a pretrained Random Forest model hosted on Hugging Face and stores job metadata in DynamoDB.

> **Educational demo only.** Do not use this project to make real payment decisions. Never upload PANs, CVVs, cardholder names, addresses, or other sensitive personal data. Use synthetic or properly anonymized data.

## What changed in this version

- Replaced the hand-written Isolation Forest with the pretrained Hugging Face Random Forest `shalev396/credit-card-fraud` (`smote_rf`).
- Added an Amazon DynamoDB table as the system of record for job metadata and processing status.
- Kept S3 for transaction uploads and processed CSV results.
- Updated IAM policies so each service receives only the S3 and DynamoDB permissions it needs.
- Updated the React UI and sample CSV for the model's required input schema.

## Model details and input requirements

**Hugging Face repository:** [shalev396/credit-card-fraud](https://huggingface.co/shalev396/credit-card-fraud)

The worker downloads the pinned Hugging Face revision `e1a08355da1528282d16ae8bc306edee5dd23232` on EC2 and loads the `model.joblib` Random Forest plus its `scaler.joblib` preprocessing artifact. The bootstrap uses Python 3.12 because the pinned NumPy 2.5.3 package requires Python 3.12 or newer. The default decision threshold is `0.57`; change `fraud_threshold` in Terraform to adjust it.

The pretrained model expects the ULB/Kaggle credit-card dataset feature schema:

- `Time`
- `V1` through `V28`
- `Amount`

`V1`–`V28` are PCA-transformed variables from the original dataset. The model cannot infer those features from ordinary raw transaction fields, merchant names, locations, or a different bank's feature set. It is therefore not a general-purpose fraud detector for arbitrary transaction CSVs.

The output CSV adds:
- `fraud_probability`: the Random Forest vote score used for ranking/thresholding; it is **not a calibrated probability**.
- `is_fraud`: `Yes` or `No`, based on the configured threshold.

The model card reports test PR-AUC of approximately 0.802, precision 0.92, and recall 0.726 at its selected threshold on its historical held-out dataset. These are the model publisher's reported evaluation results, not a performance guarantee for your own data. Its training data covers two days of European card transactions from 2013, and `Time` is measured in seconds from the first transaction in that window. Data drift and domain mismatch are important limitations. See the [model card](https://huggingface.co/shalev396/credit-card-fraud) for details.

**Model security:** the model repository includes serialized scikit-learn/joblib artifacts. Joblib/pickle artifacts can execute code when loaded. This project uses the public model repository above; review and trust the repository and pin a reviewed commit before using it outside a classroom/demo.

## AWS architecture

- **S3 data bucket:** transaction uploads, processed result CSVs, and the worker bootstrap script.
- **DynamoDB jobs table:** job ID, filename, status, creation/upload/start/completion timestamps, transaction count, flagged count, model/threshold metadata, result object key, and error/message fields.
  - Partition key: `job_id`
  - GSI `jobs-by-created`: `job_partition` + `created_at`, used to list the most recent jobs.
  - On-demand billing, server-side encryption, and point-in-time recovery are enabled.
- **API Gateway + API Lambda:** creates pre-signed upload URLs, creates DynamoDB job records, lists jobs, retrieves job details, and returns pre-signed result-download URLs.
- **S3 event + processing Lambda:** receives upload events, updates the DynamoDB job status, and submits an SSM Run Command.
- **Private S3 result storage:** the EC2 worker reads the uploaded CSV and writes the annotated CSV.
- **EC2 worker + Systems Manager:** performs CPU inference. No inbound security-group rules or SSH access are configured.
- **Hugging Face Hub:** the EC2 instance downloads the model repository and Python dependencies during first boot.
- **React/Vite frontend:** uploads CSV files directly to S3 and polls the API for job status.

### Network note

The worker is placed in the public subnet with a public IP **only to allow outbound HTTPS downloads from Hugging Face and Python package repositories**. Its security group has no inbound rules; outbound HTTPS is allowed. AWS S3 and DynamoDB gateway endpoints are configured, and Systems Manager interface endpoints remain available. There is no NAT Gateway. If your environment requires the worker to have no public IP, replace this with a NAT egress design or pre-stage the model and Python wheels in private S3.

## Prerequisites

1. AWS account and configured AWS CLI credentials.
2. Terraform 1.6+.
3. AWS CLI v2.
4. Node.js 20+ and npm.
5. Permissions to create VPC, EC2, IAM, S3, DynamoDB, Lambda, API Gateway, CloudFront, CloudWatch, and VPC endpoints.

Check your environment:

```bash
aws --version
terraform version
node --version
npm --version
aws sts get-caller-identity
```

### EC2 Worker Initialization & Replacement

(keep this in mind in case ordinary deployment causes issues: ./deploy-tofu.sh -replace="aws_instance.worker")

- **Worker Readiness (`/opt/anomaly-worker/model-ready`):** During first boot, `worker-user-data.sh.tftpl` installs Python dependencies, downloads the Hugging Face model, and creates `/opt/anomaly-worker/model-ready` as a completion flag. The processor Lambda waits for this file via SSM before running `worker.py`.
- **Forcing a Clean Bootstrap:** Because EC2 `user_data` runs only once on initial boot, run `./deploy-tofu.sh -replace="aws_instance.worker"` if a bootstrap fails midway or if you update `worker.py` in S3 without modifying `compute.tf`. This forces OpenTofu to recreate the EC2 instance and re-run `cloud-init` from scratch.


## Deployment

For an automated deployment, run `./deploy-tofu.sh` (OpenTofu), `./deploy.sh` (Terraform), or `.\deploy.ps1` (Windows PowerShell). Each script applies infrastructure, waits for the worker to register with Systems Manager, writes the frontend API URL, builds and uploads the frontend, and invalidates CloudFront. AWS CLI credentials, the selected IaC tool, and Node.js/npm must already be configured; the IaC apply may prompt for approval.

The scripts wait for SSM Agent registration, not for the model download to finish. On a first deployment or after the EC2 worker is replaced, wait until `/opt/anomaly-worker/model-ready` exists before uploading; model setup continues in the background after the worker appears Online.

### 1. Configure Terraform

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars` if required. The default region is `us-east-1`. To tune the classifier threshold, set:

```hcl
fraud_threshold = 0.57
```

The threshold must be greater than 0 and at most 1. The model card's default is 0.57.

### 2. Initialize, validate, and review

```bash
terraform init
terraform fmt -recursive
terraform validate
terraform plan
```

Review the plan before applying. The deployment creates billable AWS resources, including EC2, VPC interface endpoints, S3, DynamoDB, CloudFront, Lambda, and API Gateway. The EC2 first-boot process installs the model-compatible Python packages and downloads the pinned Hugging Face model and scaler artifacts (without installing the optional TensorFlow model), so it requires outbound HTTPS access and can take several minutes.

### 3. Create the AWS infrastructure

```bash
terraform apply
```

The deployment script waits for the EC2 worker to register with Systems Manager before completing. Model downloads continue during first boot; the processor waits for the model-ready marker before starting inference.

Check Systems Manager registration:

```bash
terraform output -raw worker_instance_id
aws ssm describe-instance-information --region "$(terraform output -raw aws_region)"
```

The instance should appear with `PingStatus` equal to `Online`. First boot also downloads the model artifacts; the worker creates `/opt/anomaly-worker/model-ready` after setup is complete.

Useful outputs:

```bash
terraform output -raw api_url
terraform output -raw frontend_bucket
terraform output -raw cloudfront_url
terraform output -raw jobs_table_name
terraform output -raw worker_instance_id
```

### 4. Configure and build the frontend

In another terminal:

```bash
cd frontend
cp .env.example .env
```

Set `VITE_API_BASE_URL` in `.env` to the complete `api_url` output, including its trailing slash:

```env
VITE_API_BASE_URL=https://YOUR_API_ID.execute-api.us-east-1.amazonaws.com/
```

Then build and deploy:

```bash
npm install
npm run build
aws s3 sync dist/ s3://YOUR_FRONTEND_BUCKET/ --delete
aws cloudfront create-invalidation --distribution-id YOUR_DISTRIBUTION_ID --paths "/*"
```

Open the `cloudfront_url` Terraform output.

### 5. Test the application

1. Use `sample-data/transactions.csv` for a UI/worker smoke test. It is synthetic and is **not** a valid substitute for real ULB/Kaggle model inputs.
2. Upload a CSV with the exact required columns `Time,V1,...,V28,Amount`.
3. The frontend requests a pre-signed S3 URL and uploads the CSV directly to S3.
4. S3 invokes the processing Lambda.
5. The processing Lambda updates the DynamoDB job and sends an SSM command to EC2.
6. The worker runs the Hugging Face Random Forest, writes a result CSV to S3, and updates DynamoDB.
7. The frontend polls job status and shows a pre-signed result download link when the job completes.

### Input data warning

The included sample file contains generated feature values for checking the upload and processing flow. It does not represent the original PCA transformation and should not be used to evaluate model quality. For meaningful evaluation, use data with the same feature definitions and preprocessing as the model's training dataset.

## DynamoDB job record

The `jobs` table stores:
- `job_id` (partition key), `job_partition` (GSI partition key), `created_at` (GSI sort key)
- `filename`, `status`, `created_at`, `uploaded_at`, `started_at`, `completed_at`
- `total_transactions`, `fraud_count`, `features_used`
- `model_name`, `threshold`, `results_key`
- `error`, `message`

CSV content is not stored in DynamoDB. S3 remains the object store for uploads and results.

## Troubleshooting

- **Job remains `Pending`:** inspect the processing Lambda CloudWatch log group (`tofu -chdir=terraform output -raw processing_lambda_log_group`) and confirm the S3 `uploads/` event notification is configured.
- **Job remains `Queued`:** inspect Systems Manager Run Command history for the worker instance. The command can be accepted while EC2 is offline; verify the instance is `Online` in Systems Manager.
- **`InvalidInstanceId` from `SendCommand`:** the worker must be a running, registered Systems Manager managed node in the same AWS account and region as the processor Lambda. Check `worker_instance_id`, `aws_region`, and `PingStatus`; inspect `/var/log/cloud-init-output.log` and the SSM Agent service if it never becomes `Online`.
- **Worker never becomes Online:** inspect EC2 status checks, IAM instance profile, SSM endpoint security group rules, and user-data logs (`/var/log/cloud-init-output.log`).
- **Worker is Online but jobs fail early:** inspect the SSM command output and verify `/opt/anomaly-worker/model-ready` and `/opt/anomaly-worker/worker.py` exist. Bootstrap readiness failures are recorded as `Failed` after 10 minutes.
- **Hugging Face download fails:** confirm outbound TCP 443, DNS resolution, and package repository access from the public subnet. The model download occurs during first boot.
- **DynamoDB AccessDenied:** check the API, processor, and worker IAM policies and the `JOBS_TABLE` environment variable.
- **CSV schema error:** ensure the file has `Time`, `V1` through `V28`, and `Amount` columns. `TransactionID` and `Class` are optional extra columns and are not model features.
- **No results link:** check the worker SSM command output, CloudWatch logs, DynamoDB job record, and S3 `results/` prefix.
- **Frontend cannot call API:** check `VITE_API_BASE_URL`, including its trailing slash, rebuild, redeploy, and invalidate CloudFront.

## Cost control and cleanup

The EC2 instance remains running until stopped or destroyed. VPC interface endpoints and EBS storage can continue to incur charges even when EC2 is stopped. DynamoDB uses on-demand billing; point-in-time recovery may also incur charges. Check current AWS pricing and set an AWS Budget.

When finished:

```bash
cd terraform
terraform destroy
```

The data and frontend S3 buckets use `force_destroy`, so their contents are deleted during teardown. Download any results you need first.

## Project structure

```text
credit-card-anomaly-detection/
├── terraform/              # AWS infrastructure, IAM, DynamoDB, networking
├── backend/
│   ├── lambda/             # API and S3-event handlers
│   └── worker/             # Hugging Face Random Forest inference worker
├── frontend/               # React + Vite web application
├── sample-data/            # Synthetic smoke-test CSV
├── ARCHITECTURE.md
└── README.md
```
