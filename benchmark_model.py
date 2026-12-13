from __future__ import annotations

import argparse
import time

import numpy as np

from greenhouse_classifier import GreenhouseClassifier


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark INT8 model inference on this device.")
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    classifier = GreenhouseClassifier(num_threads=args.threads)
    rng = np.random.default_rng(42)
    image = rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8)
    for _ in range(args.warmup):
        classifier.predict(image, threshold=0.0)

    times = []
    started = time.perf_counter()
    for _ in range(args.runs):
        prediction = classifier.predict(image, threshold=0.0)
        times.append(prediction.inference_ms)
    wall_seconds = time.perf_counter() - started

    values = np.asarray(times)
    print(f"Runtime: {classifier.runtime_name}")
    print(f"Threads: {args.threads}")
    print(f"Runs: {args.runs}")
    print(f"Inference median: {np.median(values):.2f} ms")
    print(f"Inference p95: {np.percentile(values, 95):.2f} ms")
    print(f"End-to-end throughput: {args.runs / wall_seconds:.2f} predictions/second")


if __name__ == "__main__":
    main()
