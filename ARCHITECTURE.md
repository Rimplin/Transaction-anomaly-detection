# Architecture

![AWS architecture diagram showing application data flow, IAM roles, VPC, and subnets](architecture-diagram.png)

[Download the full-resolution architecture PNG](architecture-diagram.png).

## AWS infrastructure diagram

```mermaid
flowchart LR
    Browser[User browser]
    HF[Hugging Face model repo and PyPI]
    Build[Deployment machine<br/>pinned model + Linux wheels]

    subgraph AWS["AWS account and region"]
        CF[CloudFront distribution]
        OAC[CloudFront Origin Access Control]
        WebBucket[(Private frontend S3 bucket)]
        APIGW[API Gateway HTTP API]
        ApiLambda[API Lambda]
        Processor[Processor Lambda]
        DataBucket[(Data S3 bucket<br/>uploads / results / bootstrap)]
        Jobs[(DynamoDB jobs table<br/>jobs-by-created GSI)]
        SSM[Systems Manager]
        ApiLogs[API Lambda CloudWatch logs]
        ProcessorLogs[Processor Lambda CloudWatch logs]

        subgraph VPC["VPC"]
            IGW[Internet Gateway]

            subgraph Public["Public subnet<br/>no worker"]
                PublicRT[Public route table<br/>0.0.0.0/0 to IGW]
            end

            subgraph Private["Private subnet"]
                Worker[EC2 worker<br/>no public IP or inbound rules]
                PrivateRT[Private route table<br/>no internet default route]
                SSMEndpoints[Interface endpoints<br/>SSM / ssmmessages / ec2messages]
            end

            S3Endpoint[S3 gateway endpoint<br/>private route table]
            DynamoEndpoint[DynamoDB gateway endpoint<br/>private route table]
            EndpointSG[Endpoint security group<br/>HTTPS ingress from worker]
        end

        subgraph Roles["IAM roles"]
            ApiRole[API Lambda role<br/>S3 uploads/results + DynamoDB]
            ProcessorRole[Processor Lambda role<br/>S3 uploads + DynamoDB + SSM SendCommand]
            WorkerRole[EC2 worker role and instance profile<br/>S3 uploads/bootstrap/model/wheels/results + DynamoDB + SSM]
        end
    end

    Browser -->|HTTPS: load frontend| CF
    CF -->|OAC signed origin request| WebBucket
    OAC -. grants private read .-> WebBucket
    Browser -->|HTTPS: API requests| APIGW
    APIGW -->|proxy integration| ApiLambda
    ApiLambda -->|create / query job metadata| Jobs
    ApiLambda -. creates pre-signed URLs .-> DataBucket
    Browser -->|direct pre-signed CSV PUT| DataBucket
    DataBucket -->|uploads/*.csv object-created event| Processor
    Processor -->|update queued or failed status| Jobs
    Processor -->|SendCommand: AWS-RunShellScript| SSM
    SSM -->|run inference command| Worker
    Build -->|download pinned model + Python wheels| HF
    Build -->|OpenTofu uploads bootstrap artifacts| DataBucket
    Worker -->|get CSV, script, model, and wheels| DataBucket
    Worker -->|put annotated result CSV| DataBucket
    Worker -->|update processing status and results| Jobs
    ApiLambda -. logs .-> ApiLogs
    Processor -. logs .-> ProcessorLogs
    Browser -->|pre-signed result GET| DataBucket

    Worker -->|SSM agent HTTPS| SSMEndpoints
    SSMEndpoints --> SSM
    Worker -->|S3 HTTPS| S3Endpoint
    Worker -->|DynamoDB HTTPS| DynamoEndpoint
    S3Endpoint --> DataBucket
    DynamoEndpoint --> Jobs
    PublicRT --> IGW
    PrivateRT --- S3Endpoint
    PrivateRT --- DynamoEndpoint
    EndpointSG -. attached to .-> SSMEndpoints
    WorkerRole -. assumed by .-> Worker
    ApiRole -. assumed by .-> ApiLambda
    ProcessorRole -. assumed by .-> Processor

```

The worker and Systems Manager interface endpoints are in the private subnet. The worker has no public IP, and its security group allows HTTPS only to the VPC endpoints and the S3/DynamoDB prefix lists. S3 and DynamoDB gateway routes are associated with the private route table. The deployment machine retrieves the pinned model and Python wheels and OpenTofu stages them in the data bucket before EC2 launches.

## Request and processing flow

1. The React frontend calls API Gateway `POST /upload-url`.
2. The API Lambda creates a `Pending` item in DynamoDB and returns a short-lived pre-signed S3 PUT URL.
3. The browser uploads the CSV to `s3://.../uploads/<job-id>.csv`.
4. S3 invokes the processing Lambda for objects under `uploads/`.
5. The processing Lambda marks the job `Queued` and submits an SSM Run Command to the EC2 worker. It marks dispatch failures as `Failed`.
6. OpenTofu uploads `worker.py`, the pinned model archive, and the Python 3.12 wheelhouse to S3. At first boot, EC2 installs Python 3.12 from the Amazon Linux repository through the S3 gateway endpoint, then installs dependencies and unpacks the model using only the staged S3 artifacts. The SSM command waits for setup to finish before invoking `worker.py`. The worker downloads the CSV from S3, validates the ULB feature schema, and runs the `shalev396/credit-card-fraud` Random Forest (`smote_rf`).
7. The worker writes an annotated CSV to `results/` in S3 and updates the DynamoDB item with counts, model/threshold metadata, timestamps, and result key.
8. The frontend polls `GET /jobs` and `GET /jobs/{job_id}`. The API Lambda queries DynamoDB and, when completed, returns a short-lived pre-signed download URL for the result object.

## Storage responsibilities

- **S3:** uploaded transaction CSVs, result CSVs, bootstrap worker script, pinned model, and offline Python wheelhouse.
- **DynamoDB:** job metadata and lifecycle state. The table uses `job_id` as its partition key and a `jobs-by-created` GSI for recent-job listing.
- **EC2/Systems Manager:** `worker.py` is not a Lambda function; the processor Lambda dispatches it to the EC2 instance using SSM Run Command.

## Model

The deployment machine downloads the pinned Hugging Face model revision and keeps the model files under `backend/worker/model/` (ignored by Git). OpenTofu uploads a local archive during deployment. EC2 loads the `smote_rf` model from that archive and does not contact Hugging Face. It expects `Time`, `V1`–`V28`, and `Amount`, with the PCA-transformed features matching the ULB/Kaggle dataset. The default threshold is 0.57. The score is a ranking signal rather than a calibrated probability; flags are not confirmed fraud.

## Network and security

The worker has no inbound security-group rules, no SSH access, and no public IP. S3 and DynamoDB gateway endpoints and Systems Manager interface endpoints provide the worker's AWS connectivity. The deployment machine needs internet access to prepare the pinned Hugging Face model and PyPI wheels; the worker does not need NAT or internet egress. Python 3.12 RPMs are installed from the Amazon Linux repository via the S3 gateway endpoint.

The project is a demo and does not include end-user authentication or per-user authorization. Add an identity provider and ownership checks before exposing it to multiple users.
