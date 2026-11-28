#!/usr/bin/env python3
"""EC2 worker for the Hugging Face pretrained Random Forest fraud model."""
import csv
import fcntl
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from decimal import Decimal

import boto3
import joblib
import numpy as np
import pandas as pd

MODEL_REPO = "shalev396/credit-card-fraud"
MODEL_REVISION = "e1a08355da1528282d16ae8bc306edee5dd23232"
MODEL_DIR = "/opt/anomaly-worker/hf-model"
MODEL_NAME = "smote_rf"
V_COLUMNS = [f"V{i}" for i in range(1, 29)]
INPUT_COLUMNS = ["Time", *V_COLUMNS, "Amount"]
SCALED_COLUMNS = ["Amount", "Time"]


def update_job(table, job_id, updates):
    names = {}
    values = {}
    assignments = []
    for index, (key, value) in enumerate(updates.items()):
        name_key = f"#n{index}"
        value_key = f":v{index}"
        names[name_key] = key
        values[value_key] = Decimal(str(value)) if isinstance(value, float) else value
        assignments.append(f"{name_key} = {value_key}")
    table.update_item(
        Key={"job_id": job_id},
        UpdateExpression="SET " + ", ".join(assignments),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def load_model_assets():
    model = joblib.load(os.path.join(MODEL_DIR, "model.joblib"))
    scaler = joblib.load(os.path.join(MODEL_DIR, "scaler.joblib"))
    with open(os.path.join(MODEL_DIR, "config.json"), encoding="utf-8") as handle:
        config = json.load(handle)
    return model, scaler, config


def prepare_features(path, scaler):
    frame = pd.read_csv(path)
    missing = [column for column in INPUT_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(
            "This pretrained model requires the ULB/Kaggle schema: "
            "Time, V1 through V28, Amount. Missing columns: " + ", ".join(missing)
        )

    values = frame[INPUT_COLUMNS].apply(pd.to_numeric, errors="coerce").reset_index(drop=True)
    if values.empty:
        raise ValueError("CSV contains no transaction rows.")
    if len(values) > 100000:
        raise ValueError("Worker limit is 100,000 rows per CSV.")
    if values.isna().to_numpy().any():
        bad_rows = np.flatnonzero(values.isna().any(axis=1).to_numpy())
        raise ValueError(f"Empty or non-numeric values in row(s) {bad_rows[:10].tolist()} (0-based).")

    scaled = scaler.transform(values[SCALED_COLUMNS])
    features = np.hstack([values[V_COLUMNS].to_numpy(), scaled]).astype(np.float32)
    return frame.columns.tolist(), frame, features


def main():
    if len(sys.argv) < 3:
        raise SystemExit("Usage: worker.py JOB_ID BUCKET [REGION]")

    job_id, bucket = sys.argv[1], sys.argv[2]
    region = (
        sys.argv[3]
        if len(sys.argv) > 3
        else os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or boto3.session.Session().region_name
    )
    if not region:
        raise ValueError("AWS region must be passed as an argument or configured in the environment.")

    session = boto3.session.Session(region_name=region)
    s3 = session.client("s3")
    table = session.resource("dynamodb").Table(os.environ["JOBS_TABLE"])
    threshold = float(os.environ.get("FRAUD_THRESHOLD", "0.57"))
    if not 0.0 < threshold <= 1.0:
        raise ValueError("FRAUD_THRESHOLD must be greater than 0 and at most 1.")

    lock_handle = open("/var/lock/anomaly-worker.lock", "w")
    fcntl.flock(lock_handle, fcntl.LOCK_EX)

    input_key = f"uploads/{job_id}.csv"
    output_key = f"results/{job_id}_results.csv"
    local_input = f"/tmp/{job_id}.csv"
    local_output = f"/tmp/{job_id}_results.csv"

    try:
        update_job(table, job_id, {
            "status": "Processing",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "model_name": f"{MODEL_REPO}@{MODEL_REVISION[:7]} ({MODEL_NAME})",
            "threshold": threshold,
            "error": None,
        })

        s3.download_file(bucket, input_key, local_input)
        model, scaler, config = load_model_assets()
        headers, frame, features = prepare_features(local_input, scaler)

        # Match the Hugging Face model's documented feature order:
        # V1..V28 as-is, followed by RobustScaler(Amount, Time).
        probabilities = model.predict_proba(features)[:, 1]
        flagged = probabilities >= threshold
        fraud_count = int(flagged.sum())

        with open(local_output, "w", newline="", encoding="utf-8") as handle:
            output_headers = headers + ["fraud_probability", "is_fraud"]
            writer = csv.DictWriter(handle, fieldnames=output_headers)
            writer.writeheader()
            for index, (_, source_row) in enumerate(frame.iterrows()):
                output_row = source_row.to_dict()
                output_row["fraud_probability"] = f"{float(probabilities[index]):.6f}"
                output_row["is_fraud"] = "Yes" if bool(flagged[index]) else "No"
                writer.writerow(output_row)

        s3.upload_file(
            local_output,
            bucket,
            output_key,
            ExtraArgs={"ContentType": "text/csv"},
        )

        model_config = config.get("models", {}).get(MODEL_NAME, {})
        update_job(table, job_id, {
            "status": "Completed",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "total_transactions": len(frame),
            "fraud_count": fraud_count,
            "results_key": output_key,
            "model_name": f"{MODEL_REPO}@{MODEL_REVISION[:7]} ({MODEL_NAME})",
            "threshold": threshold,
            "features_used": INPUT_COLUMNS,
            "model_default_threshold": model_config.get("threshold", 0.57),
            "message": (
                "Random Forest inference completed. Flags are model predictions, "
                "not confirmed fraud; scores are ranking signals, not calibrated probabilities."
            ),
            "error": None,
        })
        print(f"Completed {job_id}: {fraud_count}/{len(frame)} flagged at threshold {threshold}.")

    except Exception as exc:
        print(f"Worker failed: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        try:
            update_job(table, job_id, {
                "status": "Failed",
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "error": str(exc)[:500],
            })
        except Exception as status_exc:
            print(f"Could not update DynamoDB failure status: {status_exc}")
        raise
    finally:
        for path in (local_input, local_output):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass


if __name__ == "__main__":
    main()
