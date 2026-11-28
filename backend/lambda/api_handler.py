import json
import os
import re
import uuid
from decimal import Decimal
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
BUCKET = os.environ["DATA_BUCKET"]
JOBS_TABLE = dynamodb.Table(os.environ["JOBS_TABLE"])
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", "10485760"))
JOB_ID_RE = re.compile(r"^[0-9a-f-]{36}$")


def json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def response(status, payload):
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "access-control-allow-origin": "*",
        },
        "body": json.dumps(payload, default=json_default),
    }


def handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "")
    path = event.get("rawPath", "")

    try:
        if method == "POST" and path.endswith("/upload-url"):
            body = json.loads(event.get("body") or "{}")
            filename = str(body.get("filename", "transactions.csv"))
            if not filename.lower().endswith(".csv"):
                return response(400, {"error": "Please upload a .csv file."})
            if len(filename) > 180 or "/" in filename or "\\" in filename:
                return response(400, {"error": "Invalid filename."})

            size = body.get("size")
            if size is not None and (
                not isinstance(size, int) or size <= 0 or size > MAX_UPLOAD_BYTES
            ):
                return response(400, {"error": "File must be between 1 byte and 10 MB."})

            job_id = str(uuid.uuid4())
            object_key = f"uploads/{job_id}.csv"
            now = datetime.now(timezone.utc).isoformat()

            # DynamoDB is the source of truth for job metadata and status.
            JOBS_TABLE.put_item(
                Item={
                    "job_id": job_id,
                    "job_partition": "ALL",
                    "filename": filename,
                    "status": "Pending",
                    "created_at": now,
                    "uploaded_at": None,
                    "total_transactions": None,
                    "fraud_count": None,
                    "results_key": None,
                    "model_name": "shalev396/credit-card-fraud (smote_rf)",
                    "threshold": os.environ.get("FRAUD_THRESHOLD", "0.57"),
                    "error": None,
                },
                ConditionExpression="attribute_not_exists(job_id)",
            )

            upload_url = s3.generate_presigned_url(
                "put_object",
                Params={"Bucket": BUCKET, "Key": object_key, "ContentType": "text/csv"},
                ExpiresIn=900,
            )
            return response(200, {
                "job_id": job_id,
                "upload_url": upload_url,
                "object_key": object_key,
                "expires_in_seconds": 900,
            })

        if method == "GET" and path.endswith("/jobs"):
            result = JOBS_TABLE.query(
                IndexName="jobs-by-created",
                KeyConditionExpression=Key("job_partition").eq("ALL"),
                ScanIndexForward=False,
                Limit=100,
            )
            return response(200, {"jobs": result.get("Items", [])})

        if method == "GET" and "/jobs/" in path:
            job_id = path.rsplit("/", 1)[-1]
            if not JOB_ID_RE.match(job_id):
                return response(400, {"error": "Invalid job ID."})

            result = JOBS_TABLE.get_item(Key={"job_id": job_id}, ConsistentRead=True)
            job = result.get("Item")
            if not job:
                return response(404, {"error": "Job not found."})

            if job.get("status") == "Completed" and job.get("results_key"):
                job["download_url"] = s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": BUCKET, "Key": job["results_key"]},
                    ExpiresIn=900,
                )
            return response(200, job)

        return response(404, {"error": "Route not found."})

    except Exception as exc:
        print(f"API error: {type(exc).__name__}: {exc}")
        return response(500, {"error": "Internal server error."})
