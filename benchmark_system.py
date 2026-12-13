from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from greenhouse_classifier import GreenhouseClassifier, sha256_file


ROOT = Path(__file__).resolve().parent


def percentile_summary(values: list[float]) -> dict[str, float]:
    data = np.asarray(values, dtype=float)
    return {
        "median_ms": float(np.median(data)),
        "p95_ms": float(np.percentile(data, 95)),
        "p99_ms": float(np.percentile(data, 99)),
        "mean_ms": float(np.mean(data)),
    }


def cpu_temperature() -> float | None:
    path = Path("/sys/class/thermal/thermal_zone0/temp")
    try:
        return float(path.read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def throttled_status() -> str | None:
    try:
        return subprocess.run(
            ["vcgencmd", "get_throttled"], check=True, capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def default_sample() -> Path:
    samples = sorted((ROOT / "test_samples").rglob("*.jpg"))
    if not samples:
        raise FileNotFoundError("No JPG found under test_samples")
    return samples[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproducible Raspberry Pi model and pipeline benchmark.")
    parser.add_argument("--runs", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "pi5_system_benchmark.json")
    args = parser.parse_args()

    started = time.perf_counter()
    classifier = GreenhouseClassifier(num_threads=args.threads)
    cold_start_ms = (time.perf_counter() - started) * 1000.0
    rng = np.random.default_rng(42)
    random_image = rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8)
    for _ in range(args.warmup):
        classifier.predict(random_image, threshold=0.0)
    inference = []
    wall_started = time.perf_counter()
    for _ in range(args.runs):
        inference.append(classifier.predict(random_image, threshold=0.0).inference_ms)
    wall_seconds = time.perf_counter() - wall_started

    sample_path = (args.sample or default_sample()).resolve()
    pipeline = []
    for _ in range(args.warmup):
        with Image.open(sample_path) as image:
            classifier.predict(image.convert("RGB"), threshold=0.0)
    for _ in range(args.runs):
        run_started = time.perf_counter()
        with Image.open(sample_path) as image:
            classifier.predict(image.convert("RGB"), threshold=0.0)
        pipeline.append((time.perf_counter() - run_started) * 1000.0)

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "device": {
            "platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
            "cpu_count": os.cpu_count(), "cpu_temperature_c_after": cpu_temperature(),
            "throttled_status_after": throttled_status(),
            "peak_rss_kib": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
        },
        "model": {
            "runtime": classifier.runtime_name, "sha256": classifier.model_sha256,
            "size_bytes": classifier.model_path.stat().st_size, "threads": args.threads,
            "cold_start_ms": cold_start_ms,
        },
        "method": {
            "runs": args.runs, "warmup_runs": args.warmup, "fixed_rng_seed": 42,
            "pipeline_sample": str(sample_path), "pipeline_sample_sha256": sha256_file(sample_path),
        },
        "model_inference": {
            **percentile_summary(inference), "throughput_predictions_per_second": args.runs / wall_seconds,
        },
        "file_to_result_pipeline": percentile_summary(pipeline),
        "external_energy": {
            "measured": False, "joules_per_prediction": None,
            "note": "Requires an external USB-C power meter; software estimates are not substituted.",
        },
        "camera": {
            "validated_separately": True,
            "note": "Camera Module 3 is checked by camera_check.py; this benchmark isolates repeatable file and model timing.",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
