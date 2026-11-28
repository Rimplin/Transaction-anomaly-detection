# Sample CSV

`transactions.csv` is generated synthetic data intended only to smoke-test the upload, S3 event, SSM worker, DynamoDB status, and result-download flow.

Its `Time`, `V1`–`V28`, and `Amount` headers match the pretrained model's expected column names, but the generated `V` values are **not** the PCA transformation used by the ULB/Kaggle training dataset. Predictions on this file are not meaningful model evaluation.

For meaningful inference, supply the exact feature space from the ULB/Kaggle credit-card dataset (or an upstream process that reproduces the same PCA transformation).
