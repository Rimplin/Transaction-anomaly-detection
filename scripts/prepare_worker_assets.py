#!/usr/bin/env python3
"""Download the pinned model and build an offline Python 3.12 wheelhouse."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKER_DIR = ROOT / "backend" / "worker"
MODEL_DIR = WORKER_DIR / "model"
MODEL_ZIP = WORKER_DIR / "model.zip"
WHEELHOUSE_ZIP = WORKER_DIR / "wheelhouse.zip"
REQUIREMENTS = WORKER_DIR / "requirements.txt"
MODEL_REVISION = "e1a08355da1528282d16ae8bc306edee5dd23232"
MODEL_FILES = {
    "model.joblib": "947d64f878fd9b2a8754898cedc7ee6ac2c826011325f4ddb2caddf38482b226",
    "scaler.joblib": "761bf8c571e4ed1eff4af1bda27adf98e0282689a0ebf50a24af9eca9e3743ef",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_model_file(name, expected_hash):
    destination = MODEL_DIR / name
    if destination.exists() and sha256(destination) == expected_hash:
        return

    url = (
        "https://huggingface.co/shalev396/credit-card-fraud/resolve/"
        f"{MODEL_REVISION}/{name}?download=true"
    )
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=MODEL_DIR, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            request = urllib.request.Request(url, headers={"User-Agent": "worker-asset-preparer"})
            with urllib.request.urlopen(request, timeout=60) as response:
                shutil.copyfileobj(response, temporary)
            temporary.flush()
        if sha256(temporary_path) != expected_hash:
            raise ValueError(f"SHA-256 verification failed for downloaded {name}.")
        temporary_path.replace(destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def prepare_model():
    for name, digest in MODEL_FILES.items():
        download_model_file(name, digest)

    config_path = MODEL_DIR / "config.json"
    url = (
        "https://huggingface.co/shalev396/credit-card-fraud/resolve/"
        f"{MODEL_REVISION}/config.json?download=true"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "worker-asset-preparer"})
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=MODEL_DIR, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            with urllib.request.urlopen(request, timeout=60) as response:
                shutil.copyfileobj(response, temporary)
            temporary.flush()
        temporary_path.replace(config_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    with config_path.open(encoding="utf-8") as config_file:
        config = json.load(config_file)
    versions = config.get("versions", {})
    if versions.get("sklearn") != "1.9.1" or versions.get("numpy") != "2.5.3":
        raise ValueError("The downloaded model config does not match the pinned model versions.")
    if "smote_rf" not in config.get("models", {}):
        raise ValueError("The downloaded model config does not contain smote_rf.")

    temporary_zip = MODEL_ZIP.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in (*MODEL_FILES.keys(), "config.json"):
            archive.write(MODEL_DIR / name, name)
    temporary_zip.replace(MODEL_ZIP)


def prepare_wheelhouse():
    requirements_hash = sha256(REQUIREMENTS)
    if WHEELHOUSE_ZIP.exists():
        with zipfile.ZipFile(WHEELHOUSE_ZIP) as archive:
            if archive.comment.decode("ascii", errors="ignore") == requirements_hash:
                return

    with tempfile.TemporaryDirectory(prefix="worker-wheels-") as temporary_dir:
        wheels_dir = Path(temporary_dir) / "wheels"
        wheels_dir.mkdir()
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--only-binary=:all:",
                "--platform=manylinux_2_28_x86_64",
                "--platform=manylinux2014_x86_64",
                "--implementation=cp",
                "--python-version=3.12",
                "--abi=cp312",
                "--abi=abi3",
                "--abi=none",
                "--dest",
                str(wheels_dir),
                "--requirement",
                str(REQUIREMENTS),
            ],
            check=True,
        )

        temporary_zip = WHEELHOUSE_ZIP.with_suffix(".zip.tmp")
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.comment = requirements_hash.encode("ascii")
            for wheel in sorted(wheels_dir.iterdir()):
                archive.write(wheel, wheel.name)
        temporary_zip.replace(WHEELHOUSE_ZIP)


def main():
    if sys.version_info < (3, 8):
        raise SystemExit("Python 3.8 or newer is required to prepare worker assets.")

    prepare_model()
    prepare_wheelhouse()
    print(f"Prepared pinned model assets in {MODEL_DIR}")
    print(f"Prepared offline dependency archive at {WHEELHOUSE_ZIP}")


if __name__ == "__main__":
    main()
