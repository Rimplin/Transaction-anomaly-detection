import json
import os
import re
import shlex
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import boto3

ssm = boto3.client("ssm")
dynamodb = boto3.resource("dynamodb")
BUCKET = os.environ["DATA_BUCKET"]
JOBS_TABLE = dynamodb.Table(os.environ["JOBS_TABLE"])
WORKER_ID = os.environ["WORKER_ID"]
FRAUD_THRESHOLD = os.environ.get("FRAUD_THRESHOLD", "0.57")
JOB_ID_RE = re.compile(r"^[0-9a-f-]{36}$")


def update_job(job_id, updates):
    names = {}
    values = {}
    assignments = []
    for index, (key, value) in enumerate(updates.items()):
        name_key = f"#n{index}"
        value_key = f":v{index}"
        names[name_key] = key
        values[value_key] = value
        assignments.append(f"{name_key} = {value_key}")
    JOBS_TABLE.update_item(
        Key={"job_id": job_id},
        UpdateExpression="SET " + ", ".join(assignments),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def handler(event, context):
    for record in event.get("Records", []):
        key = unquote_plus(record.get("s3", {}).get("object", {}).get("key", ""))
        if not key.startswith("uploads/") or not key.lower().endswith(".csv"):
            continue

        job_id = key.rsplit("/", 1)[-1][:-4]
        if not JOB_ID_RE.match(job_id):
            print(f"Skipping unexpected upload key: {key}")
            continue

        try:
            now = datetime.now(timezone.utc).isoformat()
            update_job(job_id, {
                "status": "Queued",
                "uploaded_at": now,
                "queued_at": now,
                "error": None,
            })

            region = boto3.session.Session().region_name or "us-east-1"
            failure_values = json.dumps({
                ":failed": {"S": "Failed"},
                ":error": {"S": "Worker initialization did not finish within 10 minutes."},
                ":completed": {"S": now},
            })
            failure_update = "aws dynamodb update-item " + " ".join([
                f"--table-name {shlex.quote(os.environ['JOBS_TABLE'])}",
                f"--key {shlex.quote(json.dumps({'job_id': {'S': job_id}}))}",
                "--update-expression 'SET #status = :failed, #error = :error, #completed = :completed'",
                "--expression-attribute-names "
                + shlex.quote(json.dumps({
                    "#status": "status",
                    "#error": "error",
                    "#completed": "completed_at",
                })),
                f"--expression-attribute-values {shlex.quote(failure_values)}",
                f"--region {shlex.quote(region)}",
            ])
            command = (
                "for i in $(seq 1 120); do "
                "test -f /opt/anomaly-worker/worker.py && "
                "test -f /opt/anomaly-worker/model-ready && break; sleep 5; "
                "done; "
                "if ! test -f /opt/anomaly-worker/worker.py || "
                "! test -f /opt/anomaly-worker/model-ready; then "
                f"{failure_update}; exit 1; fi; "
                f"JOBS_TABLE={shlex.quote(os.environ['JOBS_TABLE'])} "
                f"FRAUD_THRESHOLD={shlex.quote(FRAUD_THRESHOLD)} "
                f"/opt/anomaly-worker/venv/bin/python /opt/anomaly-worker/worker.py "
                f"{job_id} {shlex.quote(BUCKET)} {shlex.quote(region)}"
            )
            result = ssm.send_command(
                InstanceIds=[WORKER_ID],
                DocumentName="AWS-RunShellScript",
                Parameters={"commands": [command]},
                TimeoutSeconds=3600,
                Comment=f"Process fraud-detection job {job_id}",
            )
            print(f"Submitted job {job_id}; SSM command {result['Command']['CommandId']}")
        except Exception as exc:
            print(f"Could not submit job {job_id}: {type(exc).__name__}: {exc}")
            try:
                update_job(job_id, {
                    "status": "Failed",
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                    "error": f"Could not queue the processing command: {str(exc)[:400]}",
                })
            except Exception as status_exc:
                print(f"Could not update DynamoDB failure status for {job_id}: {status_exc}")
            raise

    return {"statusCode": 200}
