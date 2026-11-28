# Architecture

## Request and processing flow

1. The React frontend calls API Gateway `POST /upload-url`.
2. The API Lambda creates a `Pending` item in DynamoDB and returns a short-lived pre-signed S3 PUT URL.
3. The browser uploads the CSV to `s3://.../uploads/<job-id>.csv`.
4. S3 invokes the processing Lambda for objects under `uploads/`.
5. The processing Lambda marks the job `Queued` and submits an SSM Run Command to the EC2 worker. It marks dispatch failures as `Failed`.
6. The EC2 worker downloads `worker.py` from the S3 `bootstrap/` key during first boot. The SSM command waits for the worker and model to become ready, then invokes that script. The worker downloads the CSV from S3, validates the ULB feature schema, and runs the Hugging Face `shalev396/credit-card-fraud` Random Forest (`smote_rf`).
7. The worker writes an annotated CSV to `results/` in S3 and updates the DynamoDB item with counts, model/threshold metadata, timestamps, and result key.
8. The frontend polls `GET /jobs` and `GET /jobs/{job_id}`. The API Lambda queries DynamoDB and, when completed, returns a short-lived pre-signed download URL for the result object.

## Storage responsibilities

- **S3:** uploaded transaction CSVs, result CSVs, and the bootstrap worker script.
- **DynamoDB:** job metadata and lifecycle state. The table uses `job_id` as its partition key and a `jobs-by-created` GSI for recent-job listing.
- **EC2/Systems Manager:** `worker.py` is not a Lambda function; the processor Lambda dispatches it to the EC2 instance using SSM Run Command.

## Model

The EC2 worker loads the `smote_rf` model from Hugging Face. It expects `Time`, `V1`–`V28`, and `Amount`, with the PCA-transformed features matching the ULB/Kaggle dataset. The default threshold is 0.57. The score is a ranking signal rather than a calibrated probability; flags are not confirmed fraud.

## Network and security

The worker has no inbound security-group rules and no SSH access. It is assigned to the public subnet with a public IP only because first boot and model inference setup need outbound HTTPS to Hugging Face and Python package repositories. S3 and DynamoDB use gateway endpoints; Systems Manager interface endpoints are retained. There is no NAT Gateway. For a private-only worker, use a NAT egress path or stage all model/dependency artifacts in private S3.

The project is a demo and does not include end-user authentication or per-user authorization. Add an identity provider and ownership checks before exposing it to multiple users.
